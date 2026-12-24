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
    /// Settings, Audio: "IAMF sound coding" (D-309, D-312): "follow" (default), "lossless" or "lossy". There is no AAC choice (D-312).
    static let iamfCodingKey = "iamfSoundCoding"
    /// Settings, Audio: "Allow approximate speaker mixes from Atmos and DTS:X" (D-309). Off unless switched on.
    static let iamfApproximateKey = "iamfAllowApproximate"
    /// Settings, Audio: "Opus quality (IAMF sound)", 1 to 5, default 3 (D-385).
    static let opusLevelKey = "iamfOpusLevel"
    /// The three sound-coding choices, in the order the picker lists them, with the words shown.
    static let iamfCodingChoices: [(value: String, title: String)] = [
        ("follow", "Follow the source (default)"), ("lossless", "Always lossless"), ("lossy", "Lossy (Opus)")]
    // Preferred encoder; FDK is the default because it gives better quality at the same size.
    @AppStorage(Self.encoderKey) private var encoder = "libfdk_aac"
    // How IAMF sound is stored; follows the source unless the person chooses otherwise.
    @AppStorage(Self.iamfCodingKey) private var iamfCoding = "follow"
    // Atmos and DTS:X speaker-mix-only IAMF copies: off until switched on.
    @AppStorage(Self.iamfApproximateKey) private var iamfApproximate = false
    // AAC quality 1 to 5 (both encoders, D-384); 3 is the middle, recommended setting.
    @AppStorage(Self.vbrKey) private var vbrMode = 3
    // Opus quality 1 to 5 for IAMF sound (D-385); 3 matches the default AAC quality's bit rate per channel.
    @AppStorage(Self.opusLevelKey) private var opusLevel = 3
    // Protection on by default so an unchecked lossless track is never silently degraded.
    @AppStorage(Self.protectUncheckedKey) private var protectUnchecked = true
    // What to do when a speaker layout does not fit ALAC (Apple Lossless); see SpeakerFallback.
    @AppStorage(SpeakerFallback.key) private var speakerFallback = SpeakerFallback.standard
    // Stereo Dolby Digital replacement: off until switched on (#434, D-276).
    @AppStorage(Self.replaceStereoDolbyKey) private var replaceStereoDolby = false
    // The hint about sound tracks that may be larger than needed: on until switched off (#512).
    @AppStorage(AudioReencode.suggestKey) private var suggestsReencode = true

    /// Off unless the user switched it on. Read when a job is made, and sent to the worker in the job (#434).
    static var replacesStereoDolby: Bool {
        // object(forKey:) returns nil when never written; "?? false" supplies the safe default.
        UserDefaults.standard.object(forKey: replaceStereoDolbyKey) as? Bool ?? false
    }

    /// The IAMF sound coding to use: a stored value that is no longer offered reads as "follow".
    static var iamfCoding: String {
        let stored = UserDefaults.standard.string(forKey: iamfCodingKey) ?? "follow" // never written means follow the source
        return iamfCodingChoices.contains { $0.value == stored } ? stored : "follow"
    }

    /// Off unless the user switched it on: Atmos and DTS:X may then be copied as a labelled speaker-mix-only IAMF file.
    static var iamfApproximateAllowed: Bool {
        UserDefaults.standard.object(forKey: iamfApproximateKey) as? Bool ?? false // never written means off
    }

    /// The two IAMF choices as the worker's environment variables (inspection has no settings pipe) .
    static var iamfEnvironment: [String: String] {
        let level = UserDefaults.standard.integer(forKey: opusLevelKey) // never written reads as 0, which means 3
        return ["MEEDYA_IAMF_CODING": iamfCoding, "MEEDYA_IAMF_APPROXIMATE": iamfApproximateAllowed ? "1" : "0",
                "MEEDYA_OPUS_LEVEL": String((1...5).contains(level) ? level : 3)]
    }

    /// On unless the user switched it off.
    static var protectsUnchecked: Bool {
        // Never written means protection stays on.
        UserDefaults.standard.object(forKey: protectUncheckedKey) as? Bool ?? true
    }

    /// The Opus quality, the AAC encoder and the AAC quality as they are now, for a job to keep from the moment it is added (D-400).
    static var frozenNow: FrozenAudio {
        // Never written reads as 0, which means 3 (the same reading the worker's environment uses).
        let opus = UserDefaults.standard.integer(forKey: opusLevelKey)
        let vbr = UserDefaults.standard.integer(forKey: vbrKey)
        return FrozenAudio(opusLevel: (1...5).contains(opus) ? opus : 3,
                           aacEncoder: UserDefaults.standard.string(forKey: encoderKey) ?? "libfdk_aac",
                           aacLevel: (1...5).contains(vbr) ? vbr : 3)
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
            // One AAC quality for both encoders (D-384).
            Picker("AAC quality", selection: $vbrMode) {
                // One entry per VBR mode 1 to 5; id: \.self uses the number itself as the identity.
                ForEach(1...5, id: \.self) { mode in
                    // Mark mode 3 as the default in its label; other modes show just the number.
                    Text(mode == 3 ? "3 (Default)" : "\(mode)").tag(mode)
                }
            }
            // Explains that higher modes mean larger files.
            SettingNote(summary: "1 (smallest) to 5 (best). Applies to either encoder; higher levels use more data.",
                        detail: "With Fraunhofer FDK AAC the copy is made at this FDK level. With Apple's encoder the app uses the "
                        + "level on Apple's own scale that matched this FDK level's bit rate per channel when measured. "
                        + "The Run Log says which encoder and level were used.")
            // The Opus level for IAMF sound (D-385).
            Picker("Opus quality (IAMF sound)", selection: $opusLevel) {
                ForEach(1...5, id: \.self) { level in
                    Text(level == 3 ? "3 (Default)" : "\(level)").tag(level)
                }
            }
            SettingNote(summary: "1 (smallest) to 5 (best). Sets the Opus bit rate in the optional IAMF copy.",
                        detail: "Opus is always written as variable bit rate. Level 3 gives about the same bit rate per channel as the "
                        + "default AAC quality: 104 kbit/s for each speaker pair and 52 kbit/s for each single channel.")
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
            // The optional re-encode's hint (#512). It never changes anything by itself.
            Toggle("Suggest sound tracks that may be larger than needed", isOn: $suggestsReencode)
            SettingNote(summary: "Only a hint in a file's options; sound is kept as it is unless you choose to re-encode it.",
                        detail: "For example, Dolby Digital stereo at 640 kb/s, where 192 to 256 kb/s is usual. Each file's "
                        + "options let you keep a Dolby Digital, Dolby Digital Plus or plain DTS track (the default) or re-encode it to a "
                        + "smaller one, and list what would not be kept before the job is queued.")
            // How the sound of an Eclipsa Audio (IAMF) copy is stored. There is no AAC choice (D-312).
            Picker("IAMF sound coding", selection: Binding(
                // Read: only a choice that is still offered is shown.
                get: { Self.iamfCodingChoices.contains { $0.value == iamfCoding } ? iamfCoding : "follow" },
                // Write: store the pick.
                set: { iamfCoding = $0 })) {
                ForEach(Self.iamfCodingChoices, id: \.value) { Text($0.title).tag($0.value) }
            }
            SettingNote(summary: "For the optional Eclipsa Audio (IAMF) copy: follow the source, always lossless, or lossy (Opus).",
                        detail: "Follow the source stores lossless sound without any loss and compressed sound (such as Dolby Digital) "
                        + "with Opus compression, which loses a little detail. Always lossless keeps every sample but makes a much "
                        + "larger file, and a compressed source gains nothing from it. Lossy (Opus) is smaller. There is no AAC "
                        + "choice, because the checker cannot read AAC inside IAMF. Each copy states what it did in the Run Log.")
            // Opt-in speaker-mix-only copies of Dolby Atmos and DTS:X.
            Toggle("Allow approximate speaker mixes from Atmos and DTS:X", isOn: $iamfApproximate)
            SettingNote(summary: "Lets the IAMF copy of a Dolby Atmos or DTS:X track hold only its 7.1 or 5.1 speaker mix. Off by default.",
                        detail: "The height speakers and moving sounds of Dolby Atmos and DTS:X cannot be read by software this app "
                        + "may include, so an IAMF copy can hold only the track's ordinary speaker mix. It is labelled approximate "
                        + "in the file and in the Run Log, and you are asked before it is made. Off by default.")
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
    // Permission to stop a running Time Machine backup when a job saves to the Time Machine drive (D-342); off by default.
    @AppStorage(TimeMachineRules.settingKey) private var stopTimeMachine = false
    // Whether the running job's progress is shown as a Live Activity in the menu bar (D-440, D-441); off by default.
    @AppStorage(LiveActivityRules.settingKey) private var showLiveActivity = false
    // Whether more than one copy of the app may be open (D-325); off by default.
    @AppStorage(InstanceSlots.settingKey) private var allowMoreCopies = false
    // How many copies are open, read when the page appears.
    @State private var openCopies = 1
    // What the Mac does when the whole queue finishes (stored as the choice's raw string).
    @AppStorage(CompletionChoice.key) private var whenFinished = CompletionChoice.nothing.rawValue
    // Whether the finish action also runs when some jobs failed; off by default.
    @AppStorage(CompletionChoice.alsoIfFailedKey) private var alsoIfFailed = false
    // How long lines are shown in the Properties text views (wrap or scroll sideways).
    @AppStorage(PropertiesLongLines.storageKey) private var longLines = PropertiesLongLines.wrap.rawValue
    // The Settings switch for the badges on the Properties tab; on unless switched off.
    @AppStorage(PropertiesSettings.badgesKey) private var showBadges = true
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
            // Standing permission to stop the backup that is running when a job saves to the Time Machine drive (D-342).
            Toggle(TimeMachineText.settingTitle, isOn: $stopTimeMachine)
                .help(TimeMachineText.settingHelp)
            SettingNote(summary: TimeMachineText.settingHelp,
                        detail: "Only a backup that is running when the job starts is stopped (macOS's own \"stop backup\"). Time Machine is never "
                        + "switched off and its schedule is not changed, so macOS may start another backup later, and the Run Log says if it does. "
                        + "Nothing is stopped when the app cannot tell whether the job saves to the same disk as your backups (a network share, "
                        + "a disk image or a tool that did not answer).")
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
            // More than one copy of the app at a time (D-324, D-325).
            Toggle("Allow more than one copy of MeedyaMuxer to be open at a time", isOn: $allowMoreCopies)
                .onChange(of: allowMoreCopies) { _ in openCopies = ThisCopy.openCount }
                .help("Use Jobs > New Instance to open another copy. Two copies never work on the same file.")
            SettingNote(summary: "Off unless you choose it. Use Jobs > New Instance to open another copy. Two copies never "
                        + "work on the same file, and the Mac is not put to sleep or shut down while another copy is open.")
            if !allowMoreCopies && openCopies > 1 {
                SettingNote(summary: "\(openCopies) copies are open now. They stay open until you quit them; new copies "
                            + "will not open.")
            }
            // Progress in the menu bar as a Live Activity (D-440, D-441): macOS 27.3 and later only, off by default.
            Toggle("Show progress in the menu bar (Live Activity)", isOn: $showLiveActivity)
                // Greyed out below macOS 27.3, where the system has no Live Activities for Mac apps.
                .disabled(!LiveActivityRules.systemSupportsIt)
                .help("Shows the running job's name, its percent and how many more jobs are waiting in the menu bar. Needs Live Activities to be allowed in System Settings. Off by default.")
            SettingNote(summary: LiveActivityRules.systemSupportsIt
                        ? "Off by default. Needs Live Activities to be allowed for MeedyaMuxer in System Settings."
                        : LiveActivityRules.needsNewerSystemText + ". The Dock icon badge still shows progress.",
                        detail: "While a queue runs, the menu bar (and, we expect, the Dynamic Island on a Mac that has one) shows the running "
                        + "job's name, the percent done and \"N more waiting\" when other jobs are queued. It disappears a few seconds after "
                        + "the run ends. If Live Activities are switched off in System Settings, nothing is shown and the job is not affected.")
            // Badges on the Properties tab: on unless switched off (D-335).
            Toggle("Show format badges on the Properties tab", isOn: $showBadges)
                .help("The small labels such as HDR10, 5.1 or SDH after the summary line and beside section headings. On by default.")
            SettingNote(summary: "On by default. Off hides every badge on that tab; copied and saved reports stay the same.")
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
            openCopies = ThisCopy.openCount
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
    /// The key of the switch that lets the second-eye check read cloud and network files (D-298).
    static let remoteSecondViewsKey = RemoteSecondViewSetting.key
    // Web-optimised default on: the file can start playing over a network at once.
    @AppStorage(Self.webOptimisedKey) private var webOptimised = true
    // Check-cloud-and-network-files default on (D-298): a one-eye file must not pass as 3D.
    @AppStorage(Self.remoteSecondViewsKey) private var checkRemoteSecondViews = true
    // Add-a-3D-word-to-names default off (#451, D-280 C): names are never changed unless this is switched on.
    @AppStorage(ThreeDNameWordSetting.key) private var addThreeDNameWord = false
    // Clean-up-picture-subtitle-text default on (D-300 step 3): the draft stays a draft, every change is listed.
    @AppStorage(OcrCleanupSetting.key) private var ocrCleanup = true
    // Brighten-sing-along-colours default on (D-448): the exact disc colours are written only when this is switched off.
    @AppStorage(SingAlongBrightenSetting.key) private var singAlongBrighten = true
    // Sing-along text for MKV default off (D-447): reading every picture subtitle track takes time.
    @AppStorage(SingAlongTextSetting.key) private var singAlongText = false
    // Which FFmpeg to use (D-432): automatic is the default.
    @AppStorage(FFmpegChoiceSetting.key) private var ffmpegChoice = "automatic"
    // Trash-the-source default off so originals are never removed without opt-in.
    @AppStorage(Self.trashSourceKey) private var trashSource = false
    // Which picture shape an MKV declares when a recording switches between 4:3 and 16:9; "longest" is the default.
    @AppStorage(PictureShapeChoice.key) private var pictureShape = "longest"
    // Data sidecar default on: nothing is silently dropped.
    @AppStorage(Self.dataSidecarKey) private var dataSidecar = true
    // Whether a warning about only-cosmetic losses asks every time or just continues and lists them in the Run Log.
    @AppStorage(LossNotice.choiceKey) private var cosmeticChoice = LossNotice.askEveryTime
    // Where a batch-wide "Add Dolby Vision" reaches (D-362): the main video only unless switched.
    @AppStorage(HDRAddScope.key) private var hdrAddScope = HDRAddScope.main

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
            // Where the batch-wide "Add Dolby Vision" reaches (D-362); a Binding guards against an unknown stored value.
            Picker("Add Dolby Vision to", selection: Binding(
                // Read: only a known value is shown; anything else is the main video only.
                get: { HDRAddScope.all.contains(hdrAddScope) ? hdrAddScope : HDRAddScope.main },
                // Write: store the user's pick.
                set: { hdrAddScope = $0 })) {
                // One entry per choice, titled by HDRAddScope.title.
                ForEach(HDRAddScope.all, id: \.self) { Text(HDRAddScope.title($0)).tag($0) }
            }
            // What the choice means, and what it does not change.
            SettingNote(summary: "The main video is the first video track, the one players show. A file's own options can still tick any track.",
                        detail: "The main video is the first video track, the one players show. A file's own options can still tick any track. "
                        + "It never re-encodes the picture. Removals are not affected. Each extra track makes the job longer.")
            // Web-optimised switch (moov atom before the media data, the "fast start" layout).
            Toggle("Make MP4 and MOV files web-optimised", isOn: $webOptimised)
            // Explains the extra pass, the free space needed and that edits follow the setting.
            SettingNote(summary: "Puts the file's index at the front so a player reading it over a network can start at once.",
                        detail: "Puts the index of every new MP4, M4A and MOV file at the front, so a player reading it over a network "
                        + "can start at once. It takes one extra pass over the file and needs about the file's size in free "
                        + "space; without room, the file is saved as it is and the Run Log says why. Saving an edit of an "
                        + "existing file (chapters, Metadata, track titles) follows this setting too, even if that means "
                        + "rewriting the file once; with it off, edits keep the layout. MKV files need no such step.")
            // Second-eye check on cloud and network files (D-298).
            Toggle("Check cloud and network files for a missing second eye", isOn: $checkRemoteSecondViews)
            // Plain caption: what it does and the download warning.
            SettingNote(summary: "Reading such a file to look for the second eye may download it from the cloud drive or network.",
                        detail: "A 3D MKV file is read in a few short places to see whether its second eye is really there. On a cloud "
                        + "drive or a network disk, reading may download the whole file and can take minutes. Switch this off to "
                        + "leave such files unchecked; the Properties row then says the check was switched off in Settings.")
            // 3D word in output names (#451, D-280 C).
            Toggle("Add a 3D word to the names of 3D files", isOn: $addThreeDNameWord)
            SettingNote(summary: "For example Film.3D.HSBS.mkv, which Kodi and Infuse read to show the file as 3D. Off unless you switch it on.",
                        detail: "When a 3D file is saved under a name the app makes, the word is added after the file's own name: HSBS or "
                        + "FSBS for side by side (half or full width), HTAB or FTAB for top and bottom, and MVC for a file with a separate "
                        + "picture for each eye. It is left out when the 3D layout is not clear, when the right eye comes first, when you "
                        + "set the Stereoscopic choice yourself, when the name already says 3D, and when you type the name yourself. "
                        + "Nothing in the file changes; only the name.")
            // Picture-subtitle cleanup switch (D-300 step 3).
            Toggle("Clean up music notes and punctuation read from picture subtitles", isOn: $ocrCleanup)
            // Plain caption: what changes, and what is always kept.
            SettingNote(summary: "Fixes a music note or a bracket that the reader got wrong in the draft text of a picture subtitle.",
                        detail: "When the app reads text out of a picture subtitle (Blu-ray, DVD or digital TV), the reader often turns the "
                        + "music note into a letter or symbol such as J, s or &, or a square bracket into the letter I. A short list of "
                        + "careful rules puts the note or bracket back, only where one clearly belongs and never inside a word or a name. "
                        + "The draft text and its review file show every change and the reader's own text, and your original "
                        + "subtitle file is never touched. Switch this off to keep exactly what the reader produced.")
            // Sing-along text for MKV (D-447).
            Toggle("Make sing-along text for MKV files", isOn: $singAlongText)
            // Plain caption: what it does and what is kept.
            SettingNote(summary: "Turns an animated sing-along picture subtitle track into a text track that keeps its colours.",
                        detail: "Some discs show the words of a song with a colour that sweeps along as each word is sung. This is drawn as "
                        + "thousands of pictures. With this on, an MKV made from such a disc also gets a text track (ASS) in which each word "
                        + "changes colour at the same moment, taken from the real colours of the pictures. The original picture subtitles are "
                        + "always kept as they were. Lost in the text track: the bevel shading, the bold growth of the word being sung, the "
                        + "sparkles, the strip behind the text and the fades. MP4 and MOV check for such a track whenever picture subtitles "
                        + "are saved, whatever this switch says. It is off by default because the check reads every picture subtitle track.")
            // Brighten the sing-along colours (D-447).
            Toggle("Brighten sing-along colours", isOn: $singAlongBrighten)
            // Plain caption.
            SettingNote(summary: "Makes the sing-along text brighter without changing its colours.",
                        detail: "The colours on the disc are dim. On (the default) raises their brightness, keeping each colour's hue and keeping "
                        + "the three (not yet sung, being sung, sung) clearly different from each other over bright video. Off writes the exact "
                        + "disc colours. Either way the exact disc colours are recorded in the sing-along data file and the original picture "
                        + "subtitles are kept.")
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
            // Which FFmpeg to use (D-432).
            Picker("FFmpeg to use", selection: Binding(
                // Read: validate the stored value against the known options.
                get: { FFmpegChoiceSetting.all.contains(ffmpegChoice) ? ffmpegChoice : "automatic" },
                // Write the user's pick.
                set: { ffmpegChoice = $0 })) {
                // One entry per choice, titled by FFmpegChoiceSetting.title.
                ForEach(FFmpegChoiceSetting.all, id: \.self) { Text(FFmpegChoiceSetting.title($0)).tag($0) }
            }
            // Plain caption: what automatic does and that the Run Log names the one used.
            SettingNote(summary: "Automatic uses an FFmpeg installed on this Mac only when it can do something the one inside the app cannot.",
                        detail: "The app carries its own FFmpeg and FFprobe. Automatic uses the one installed on this Mac first only when "
                        + "it has FDK AAC, the x265 encoder or an AV1 decoder that the app's own lacks; otherwise the app's own is used. "
                        + "Exact HDR chapter pictures and IAMF audio use whichever one can do them. ffmpeg and ffprobe always come from "
                        + "the same one. If the one you choose is missing, the other is used and the Run Log says so. "
                        + "The Run Log names the one used and why.")
        }
    }
}

/// The quick check of a joined file (D-330): off unless the person turns it on.
enum JoinQuickCheck {
    // The UserDefaults key; a missing value reads as off, which keeps the full check.
    static let key = "joinQuickCheck"
}

/// How sections that start between keyframes are started, for joins (docs/plans/exact-starts.md 4.11, D-050).
private struct JoiningSettings: View {
    // How a join starts a section between keyframes in MP4 and MOV: automatic, hidden lead-in, re-compression or keyframe.
    @AppStorage(StartChoice.mp4Key) private var mp4 = "automatic"
    // The same choice for MKV (only automatic or keyframe).
    @AppStorage(StartChoice.mkvKey) private var mkv = "automatic"
    // Whether a joined file is looked up in the catalogs; off by default.
    @AppStorage(JoinLookup.key) private var lookup = false
    // Whether a joined MKV is only partly checked; off by default (D-330).
    @AppStorage(JoinQuickCheck.key) private var quickCheck = false
    // Which answer is selected first when the audio must be converted to join (D-487); "majority" by default.
    @AppStorage(JoinAudioChoice.key) private var audioPreselect = "majority"
    // The most the sound of an MP4 or MOV join may drift from its pictures, in milliseconds (D-496); 20 by default, 0 = off.
    @AppStorage(JoinSoundDrift.key) private var soundDriftLimit = JoinSoundDrift.defaultLimit
    // What to do when a join would drift more than that (D-497): "refuse", "ask" (default) or "keep".
    @AppStorage(JoinSoundDrift.overKey) private var overLimit = JoinSoundDrift.defaultOverLimit
    // What is being typed in the drift limit field, or nil when it is not being edited (the saved value is shown then).
    @State private var driftDraft: String?
    // Whether the drift limit field has the keyboard.
    @FocusState private var driftFocused: Bool

    /// Saves what was typed in the drift limit field (made usable by `JoinSoundDrift.commit`) and goes back to showing the saved value.
    /// A text that is not a whole number leaves the saved limit as it was.
    private func commitDriftDraft() {
        // Nothing was typed.
        guard let draft = driftDraft else { return }
        // Save the usable number (or keep the saved one).
        soundDriftLimit = JoinSoundDrift.commit(draft, previous: JoinSoundDrift.limit(stored: soundDriftLimit)).limit
        // Show the saved value again.
        driftDraft = nil
    }

    var body: some View {
        // Shared settings-page wrapper with the Joining title.
        SettingsPage(title: SettingsSection.joining.title) {
            // Catalog lookup switch for joined files.
            Toggle("Look up catalog metadata for joined files", isOn: $lookup)
            // Says tags go into the joined file only and a failed lookup never stops the join.
            SettingNote(summary: "A joined file is looked up in the chosen catalogs; the tags go into the joined file only.",
                        detail: "When on, a joined file is looked up in the catalogs chosen under Catalogs and the tags are written into the joined file only (no sidecar files or artwork). A lookup that is not sure follows the Catalogs choice. A lookup that fails never stops the join.")
            // The quick check (D-330), off by default.
            Toggle("Quick check of joined MKV files (join points and end only)", isOn: $quickCheck)
            // Says plainly what is given up.
            SettingNote(summary: "Off: every packet of a joined file is checked. On: the file is only partly checked.",
                        detail: "When on, a joined MKV is compared with its clips only around each join point and at the end, "
                        + "and checked for keyframes missing from its index. This is faster for very large files, but a packet "
                        + "lost or changed elsewhere would not be found. The Run Log says that the file was only partly "
                        + "checked. Where the quick check cannot be made or does not agree, every packet is checked. MP4 and "
                        + "MOV output are always checked in full.")
            // Which answer the join audio box selects first (D-487); the box is still shown every time.
            Picker("When joined audio must be converted, select first", selection: Binding(
                // Read: validate the stored value against the known options.
                get: { JoinAudioChoice.setting(stored: audioPreselect) },
                // Write the user's pick.
                set: { audioPreselect = $0 })) {
                // One entry per value, titled by JoinAudioChoice.title.
                ForEach(JoinAudioChoice.all, id: \.self) { Text(JoinAudioChoice.title($0)).tag($0) }
            }
            // Says what it does and that the box is still shown.
            .help("Chooses which answer is already selected in the \"Choose how to join the audio\" box. The box is always shown.")
            // Plain caption with every term defined.
            SettingNote(summary: JoinAudioChoice.note, detail: JoinAudioChoice.noteDetail)
            // How far the sound of an MP4 or MOV join may drift from its pictures (D-496): a whole number the person types, 0 to 100.
            HStack {
                // The number field: what is typed stays as typed; it is made usable (empty reads as 20, above 100 as 100) when Return is
                // pressed, the field is left or Settings closes, so typing 5 into an emptied field gives 5.
                TextField("Largest sound drift allowed in an MP4 or MOV join (ms)", text: Binding(
                    get: { driftDraft ?? String(JoinSoundDrift.limit(stored: soundDriftLimit)) },
                    set: {
                        // Kept exactly as typed and never saved per keystroke (so "12" is not saved on the way to "12.5"); it is saved on Return,
                        // on leaving the field and when Settings closes (JoinSoundDrift.savesWhileTyping is false).
                        driftDraft = JoinSoundDrift.typing($0)
                    }))
                    .frame(maxWidth: 380)
                    // Return saves it.
                    .onSubmit { commitDriftDraft() }
                    // Leaving the field saves it too.
                    .focused($driftFocused)
                    .onChange(of: driftFocused) { focused in if !focused { commitDriftDraft() } }
                    // Closing Settings saves it as well.
                    .onDisappear { commitDriftDraft() }
                // Up and down by one millisecond within the allowed range.
                Stepper("", value: Binding(get: { JoinSoundDrift.limit(stored: soundDriftLimit) }, set: { soundDriftLimit = $0; driftDraft = nil }),
                        in: 0...JoinSoundDrift.hardCap).labelsHidden()
            }
            // Says what it does.
            .help("A join whose sound would drift further than this from its pictures is refused. 0 keeps the earlier rule. Highest allowed: 100 ms late, and sound that is early (before its picture) by more than 60 ms is always refused.")
            // The value in force, with a warning above 45 ms and the highest allowed value.
            Text(JoinSoundDrift.status(JoinSoundDrift.limit(stored: soundDriftLimit))).font(.caption).foregroundStyle(.secondary)
            // What is typed is not a whole number: say so, and keep the saved value.
            if let draft = driftDraft, JoinSoundDrift.entry(draft) == .notWhole {
                Text(JoinSoundDrift.wholeOnlyNote).font(.caption).foregroundStyle(.red)
            // A whole number above the cap: say what will be used.
            } else if let draft = driftDraft, JoinSoundDrift.wasClamped(draft) {
                Text("Highest allowed is \(JoinSoundDrift.hardCap) ms; \(JoinSoundDrift.hardCap) is used.").font(.caption).foregroundStyle(.secondary)
            }
            SettingNote(summary: JoinSoundDrift.note, detail: JoinSoundDrift.noteDetail)
            // What to do when a join would drift more than that limit (D-497).
            Picker("When a join would drift more than the limit", selection: Binding(
                get: { JoinSoundDrift.overLimit(stored: overLimit) },
                set: { overLimit = $0 })) {
                // One entry per choice, titled by JoinSoundDrift.overTitle.
                ForEach(JoinSoundDrift.overChoices, id: \.self) { Text(JoinSoundDrift.overTitle($0)).tag($0) }
            }
            // Says what each does and that the hard cap always applies.
            .help("Refuse stops the join. Ask each time shows the figure and needs Join anyway. Keep with a warning makes the join and says so. A join with sound more than 100 ms late or more than 60 ms early is always refused.")
            SettingNote(summary: JoinSoundDrift.overNote, detail: JoinSoundDrift.overNoteDetail)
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
            // Says what Automatic does for MKV (frame-exact starts first), when it falls back, and that the choice applies to later work.
            SettingNote(summary: "Automatic aims for frame-exact starts; applies to joins and trims started after you change it.",
                        detail: "Automatic tries to start every section on the exact frame you chose, so a join is frame-precise. "
                        + "For HEVC video it re-compresses the frames between that frame and the next keyframe without any loss, "
                        + "and copies everything after. Where that is not possible (for example H.264 video, interlaced or 4:2:2 video, or "
                        + "FFmpeg with x265 or MKVToolNix missing) the section starts at the keyframe before, and the Run Log says "
                        + "why, or the app asks you first. Always start at a keyframe never re-compresses. Applies to joins started after you change it. You "
                        + "can also choose a method for one section in the player.")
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
    // Automatically make a picture for each chapter that has none; on by default (D-370).
    @AppStorage(ChapterPictureSettings.automaticKey) private var automatic = ChapterPictureSettings.automaticDefault
    // Show pictures in the chapter list; on by default.
    @AppStorage(ChapterPictureSettings.showKey) private var show = true
    // How many seconds into a chapter an automatic picture looks for a clear picture; 5 by default (D-374).
    @AppStorage(ChapterPictureSettings.lookKey) private var look = ChapterPictureSettings.lookDefault
    // Chapters that are entirely blank and shorter than this many seconds are removed automatically; 5 by default, 0 is off (D-394).
    @AppStorage(ChapterPictureSettings.blankKey) private var blankSeconds = ChapterPictureSettings.blankDefault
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
            Toggle("Make chapter pictures automatically", isOn: $automatic)
                .help("When a file with chapters becomes an MP4, M4V or MOV, each chapter without a picture gets the frame at its start. Pictures already there are kept. About 0.3 MB each.")
            // How far into a chapter the automatic picture looks (D-374).
            Stepper(value: $look, in: ChapterPictureSettings.lookMin...ChapterPictureSettings.lookMax) {
                Text("Look up to \(look) second\(look == 1 ? "" : "s") into each chapter")
            }
            // Says what the choice does and what it falls back to.
            SettingNote(summary: "An automatic picture is the first clear picture without text in this many seconds of the chapter.",
                        detail: "An automatic chapter picture is the first clear picture without text in the first seconds of the chapter, "
                        + "so a black opening, a flat colour, a fade or a title card is passed over. If none is found, the chapter's first "
                        + "frame is used. The picture is never taken from the next chapter. The text is found on this Mac and nothing is sent anywhere.")
            // The blank-chapter limit (D-394); 0 turns the removal off.
            Stepper(value: $blankSeconds, in: ChapterPictureSettings.blankMin...ChapterPictureSettings.blankMax) {
                Text(blankSeconds == 0 ? "Remove blank chapters: off" : "Remove blank chapters shorter than \(blankSeconds) second\(blankSeconds == 1 ? "" : "s")")
            }
            // Says what is removed, what is never removed, and that Undo puts it back.
            SettingNote(summary: "A chapter in which every picture is blank (one flat colour, black or white) and that is this short is removed when the chapter editor opens a file's chapters or Generate Chapter Pictures runs. 0 turns it off.",
                        detail: "Only a chapter that still has its automatic name (Chapter 1, Chapter 2 and so on), has no picture you chose, and that you did not add or change is removed. The chapter before it is made longer to fill the time, or, for the first chapter, the next one starts at 0, so there is no gap. A long blank chapter such as an intermission is never removed. It is one step: Edit, Undo puts it back. The file itself is not changed; only the chapters written into the new file.")
            // Whether the chapter list shows the thumbnails.
            Toggle("Show chapter pictures in the chapter list", isOn: $show)
            // Lists the formats that can and cannot hold chapter pictures.
            SettingNote(summary: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files.",
                        detail: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files. MKV, WebM, FLAC and Ogg cannot hold them, and the app lists each picture it leaves out before saving.")
            // The Suggest Chapters group: advanced flash distance, Reset to Defaults and Clear Analysis Cache (#294).
            SuggestChaptersSettingsGroup()
        }
    }
}

/// Settings, Pictures (D-129, D-131, D-133): the picture sizes can only be LOWERED from the owner's numbers (5000 and 2160
/// pixels on the longest side), the offer to remove black bars, and whether the place a picture was taken is kept.
private struct PictureLimitSettings: View {
    // Largest cover picture side in pixels; starts at 5000 and can be raised to 10000 (D-377).
    @AppStorage(PictureSettings.coverKey) private var cover = PictureSettings.coverDefault
    // Largest chapter picture side in pixels; starts at 2160 and can be raised to 4320 (D-377).
    @AppStorage(PictureSettings.chapterKey) private var chapter = PictureSettings.chapterDefault
    // Whether to offer black-bar removal in a chapter's menu; on by default.
    @AppStorage(PictureSettings.barsKey) private var bars = true
    // Whether to keep GPS location in a picture; off by default for privacy.
    @AppStorage(PictureSettings.locationKey) private var location = false
    // Whether to note picture-area signals (AFD, Dolby Vision Level 5, MP4 clean aperture, MKV crop) in the .meedyameta file; off by default.
    @AppStorage(DisplaySignalsSetting.key) private var displaySignals = false
    // Whether to write a whole-film crop into the new file when one confirmed stretch covers the whole film; off by default.
    @AppStorage(HideBarsSetting.key) private var hideBars = false
    // Whether to add Dolby Vision Level 5 picture-area data to video that already has Dolby Vision; off by default.
    @AppStorage(DolbyVisionLevel5Setting.key) private var dolbyVisionLevel5 = false
    // Whether to add picture-shape flags (AFD) to H.264 and HEVC video; off by default.
    @AppStorage(PictureShapeFlagsSetting.key) private var pictureShapeFlags = false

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
            // Explains the defaults, how far they can be raised and why there is a ceiling.
            SettingNote(summary: "The longest side of a picture the app makes is at most this many pixels. You can raise the numbers up to the ceiling or lower them.",
                        detail: "The longest side of a picture the app makes is at most this many pixels, and its shape is kept. The numbers "
                        + "start at \(PictureSettings.coverDefault) for cover art and \(PictureSettings.chapterDefault) for chapter pictures. "
                        + "You can raise them to \(PictureSettings.coverCeiling) and \(PictureSettings.chapterCeiling) (8K) or lower them. "
                        + "The ceilings keep reading a picture from running the Mac short of memory. Pictures taken from the film follow the "
                        + "chapter picture number. A file format that cannot hold a picture this large has the picture made smaller only as far "
                        + "as that format needs, and the app lists it before you agree. Pictures that are already inside a file are copied as they are.")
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
            // Picture-area signals switch.
            Toggle("Copy picture-area signals into the .meedyameta file", isOn: $displaySignals)
            // Says what is noted, how it is read and that it is off by default.
            SettingNote(summary: "Off by default. Notes any crop or picture-area signals found in the saved video, naming where each came from.",
                        detail: "When the app writes a .meedyameta file, it also notes any crop or picture-area signals found in the video (AFD, "
                        + "Dolby Vision Level 5, MP4 clean aperture, MKV crop), naming where each came from. Reading them takes two extra passes "
                        + "over the video (three with Dolby Vision) and can take a while on a large file on a network drive; a step that takes "
                        + "longer than 10 minutes is stopped and nothing is noted. Off by default. Many players ignore these signals, and the video itself is not changed.")
            // Whole-film crop switch.
            Toggle("Hide the black bars for the whole film", isOn: $hideBars)
            // Says what is written, what plays it and the limits.
            SettingNote(summary: "Off by default. Notes in the new file which part of the picture to show. The picture is not changed.",
                        detail: "Notes in the new file which part of the picture to show. The picture is not changed, and the original is never touched. "
                        + "Players built on FFmpeg (such as VLC and mpv) follow it; Apple's players ignore it. Only when the same bars run from "
                        + "start to end, you confirmed them with Find Black Bars… in Properties, the video has no crop of its own, and an MP4 or "
                        + "MOV has one picture shape. The new file is read back, and nothing is saved if it does not say what was meant.")
            // Dolby Vision Level 5 switch.
            Toggle("Add Dolby Vision picture-area data (Level 5)", isOn: $dolbyVisionLevel5)
            // Says what is written, what plays it and the limits.
            SettingNote(summary: "Off by default. For video that already has Dolby Vision. Tells Dolby Vision televisions where the picture is.",
                        detail: "For video that already has Dolby Vision (it is never added just for this). Tells Dolby Vision televisions where the picture is "
                        + "during each black-bar stretch you confirmed with Find Black Bars… in Properties, so some can fit it to the screen. The picture is "
                        + "not re-encoded, the original is never touched, and the new file is read back (nothing is saved if it differs). Apple's players "
                        + "ignore it, and few players use it. Dolby Vision 7 needs Change Dolby Vision 7 to 8.1 in the same run; a video that already says "
                        + "where its picture is keeps that.")
            // Picture-shape flags (AFD) switch.
            Toggle("Add picture-shape flags (AFD)", isOn: $pictureShapeFlags)
            // Says what is written, what uses it and the limits.
            SettingNote(summary: "Off by default. For H.264 and HEVC video. Some televisions and broadcast equipment use it to fit the picture.",
                        detail: "Writes an Active Format Description into the new file's video for each black-bar stretch you confirmed with Find Black Bars… "
                        + "in Properties (every other picture is marked as the whole frame). Some televisions and broadcast equipment use it to fit the "
                        + "picture; Apple's players and most apps ignore it. The picture is not re-encoded, the original is never touched, and the new "
                        + "file is read back (nothing is saved if it differs). A video that already carries these flags keeps them.")
        }
    }
}

// The product name shown in window titles, dialogs and the Run Log header.
private let appTitle = "MeedyaMuxer"

/// This copy of the app among the copies open now (D-324, D-325, D-326; InstanceSlots.swift and FileClaims.swift).
@MainActor
private enum ThisCopy {
    // Taken the first time it is read, at launch, and kept until the app ends.
    static let slots = InstanceSlots(folder: InstanceSlots.supportFolder.appendingPathComponent("instances"),
                                     build: Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "",
                                     bundle: Bundle.main.bundleURL.path,
                                     replacing: InstanceSlots.replacedProcess(ProcessInfo.processInfo.environment))
    static let claims = FileClaims(folder: InstanceSlots.supportFolder.appendingPathComponent("claims"),
                                   launch: slots.record.launch, copy: slots.number ?? 0)
    static let settingsLock = SettingsLock(folder: InstanceSlots.supportFolder.appendingPathComponent("instances"))
    /// This copy's number; nil when every slot was taken.
    static var number: Int? { slots.number }
    /// True while this launch is handing over to a copy already open, and will quit.
    static var steppingAside = false
    /// Files opened with a launch that is handing over.
    static var handedFiles: [URL] = []

    /// Running copies that take no slot: build 81 and older, told by their Info.plist, or (should that plist have been
    /// replaced under a running copy) one that started well before this one and holds no slot.
    static var olderCopies: [NSRunningApplication] {
        let identifiers = [AppIdentity.bundleID] + AppIdentity.previousBundleIDs
        let slotted = Set(slots.others().map(\.pid))
        let started = NSRunningApplication.current.launchDate ?? Date()
        return NSWorkspace.shared.runningApplications.filter { app in
            guard let identifier = app.bundleIdentifier, identifiers.contains(identifier), !app.isTerminated,
                  app.processIdentifier != getpid(), app.processIdentifier != slots.replacing else { return false }
            let info = app.bundleURL.flatMap { NSDictionary(contentsOf: $0.appendingPathComponent("Contents/Info.plist")) }
            if info?[InstanceSlots.infoKey] == nil { return true }
            guard !slotted.contains(app.processIdentifier), let launched = app.launchDate else { return false }
            return launched < started.addingTimeInterval(-10)
        }
    }

    /// Whether any other copy of the app is open.
    static var otherOpen: Bool { !slots.others().isEmpty || !olderCopies.isEmpty }
    /// How many copies are open, this one included.
    static var openCount: Int { 1 + slots.others().count + olderCopies.count }
    /// Whether this launch does the install work: a copy an install has just opened always does.
    static var seesToInstall: Bool {
        InstanceSlots.justInstalled(ProcessInfo.processInfo.environment) || !otherOpen || number == 1
    }
    /// What every worker is told about this copy.
    static var environment: [String: String] {
        InstanceSlots.workerEnvironment(launch: slots.record.launch, number: number, otherOpen: otherOpen)
    }

    /// Puts the same into this app's own environment, which every worker it starts is given. Whether another copy is
    /// open changes while the app runs, so this is called again before work starts.
    static func exportEnvironment() {
        for (name, value) in environment { setenv(name, value, 1) }
    }

    /// Words for why the Mac may not be put to sleep or shut down, or nil when no other copy is open.
    static var finishBlocker: String? {
        InstanceSlots.finishBlocker(others: slots.others().map(\.copy), olderOpen: !olderCopies.isEmpty)
    }

    /// Jobs > New Instance: another copy of this app, or a plain refusal when nine are open.
    static func openAnother() {
        guard slots.others().count < InstanceSlots.maximum - 1 else { return say("Nine copies are already open.") }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.createsNewApplicationInstance = true
        configuration.environment = InstanceSlots.newInstanceEnvironment
        NSWorkspace.shared.openApplication(at: Bundle.main.bundleURL, configuration: configuration) { _, error in
            guard let error else { return }
            let reason = error.localizedDescription
            DispatchQueue.main.async { MainActor.assumeIsolated { say("Another copy could not be opened. " + reason) } }
        }
    }

    private static func say(_ words: String) {
        let alert = NSAlert()
        alert.messageText = words
        alert.runModal()
    }

    /// A launch that gives way: hands its files to the open copy, brings that copy forward and quits. A message is shown
    /// only when the open copy is another build, or when every copy number is taken.
    static func handOver() {
        let candidates = olderCopies.map { (pid: $0.processIdentifier, since: $0.launchDate?.timeIntervalSince1970 ?? 0) }
            + slots.others().filter { $0.pid > 0 }.map { (pid: $0.pid, since: $0.since) }
        let open = InstanceSlots.target(candidates.filter { NSRunningApplication(processIdentifier: $0.pid) != nil })
            .flatMap { NSRunningApplication(processIdentifier: $0) }
        let bundle = open?.bundleURL
        let info = bundle.flatMap { NSDictionary(contentsOf: $0.appendingPathComponent("Contents/Info.plist")) }
        let build = info?["CFBundleVersion"] as? String ?? "unknown"
        let finish = {
            open?.activate(options: [.activateIgnoringOtherApps])
            NSApplication.shared.terminate(nil)
        }
        if number == nil || (open != nil && build != slots.record.build) {
            NSApplication.shared.setActivationPolicy(.accessory)
            NSApplication.shared.activate(ignoringOtherApps: true)
            let alert = NSAlert()
            alert.messageText = number == nil ? "Nine copies are already open." : "Another MeedyaMuxer is already open"
            if number != nil, let bundle {
                alert.informativeText = "Build \(build), in \(bundle.deletingLastPathComponent().path), is open, so this "
                    + "one (build \(slots.record.build)) will quit. Quit the open one first to use this one."
            }
            alert.runModal()
        }
        guard let bundle else {
            notHandedOver("The open copy of MeedyaMuxer could not be found.")
            return finish()
        }
        guard !handedFiles.isEmpty else { return finish() }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.createsNewApplicationInstance = false
        NSWorkspace.shared.open(handedFiles, withApplicationAt: bundle, configuration: configuration) { _, error in
            let reason = error?.localizedDescription
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if let reason { notHandedOver("The open copy did not take the files. \(reason)") }
                    finish()
                }
            }
        }
    }

    /// Never quits without saying so when something went wrong: names the files that were not passed on.
    private static func notHandedOver(_ why: String) {
        NSApplication.shared.setActivationPolicy(.accessory)
        NSApplication.shared.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = why
        let names = handedFiles.map(\.lastPathComponent).joined(separator: "\n")
        alert.informativeText = names.isEmpty ? "This copy will quit."
            : "This copy will quit. Open these files in the other copy:\n\(names)"
        alert.runModal()
    }
}

/// A Settings page of a copy that does not hold the Settings lock: a banner, and its controls greyed out.
private struct SettingsGate<Content: View>: View {
    @ObservedObject var lock: SettingsLock
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            if !lock.mine {
                Label("Another copy of MeedyaMuxer has Settings open. Close Settings there to change settings here.",
                      systemImage: "lock")
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(Color.secondary.opacity(0.12))
            }
            content().disabled(!lock.mine)
        }
        .background(SettingsLockWindow(lock: lock))
    }
}

/// Holds the Settings lock while the window this view is in is open. The window is only hidden when closed, so this
/// follows the window rather than the view appearing.
private struct SettingsLockWindow: NSViewRepresentable {
    let lock: SettingsLock

    final class Reader: NSView {
        var lock: SettingsLock?
        private var observers: [NSObjectProtocol] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            guard let window else { return }
            let lock = lock
            let centre = NotificationCenter.default
            observers = [
                centre.addObserver(forName: NSWindow.didBecomeKeyNotification, object: window, queue: .main) { _ in lock?.take() },
                centre.addObserver(forName: NSWindow.willCloseNotification, object: window, queue: .main) { _ in lock?.release() },
            ]
            DispatchQueue.main.async { lock?.take() }
        }

        deinit { observers.forEach(NotificationCenter.default.removeObserver) }
    }

    func makeNSView(context: Context) -> Reader {
        let view = Reader()
        view.lock = lock
        return view
    }

    func updateNSView(_ view: Reader, context: Context) {}
}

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
    /// Sound tracks the person chose to re-encode (#512). Empty keeps every track.
    let audio_reencode: [AudioReencodeJob]
    /// The Settings hint, so the Run Log can name a large track that was kept.
    let suggest_audio_reencode: Bool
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
    /// The per-file Stereoscopic choice (#447): "off", "left_right", "right_left", "top_bottom" or "bottom_top". Nil, and so
    /// absent from the job, means Auto: the worker changes nothing. A worker without the key ignores it.
    let stereoscopic: String?
    /// The IAMF sound to put inside the movie as an extra track (D-309, #345). Nil, and so absent from the job, adds none. A worker
    /// without the key ignores it.
    let iamfInMovie: IAMFJobOptions?
    /// Whether to make a picture for each chapter that has none when the output is an MP4, M4V or MOV (D-370): the per-file choice
    /// in the chapter editor, else the setting, resolved when the job is queued. A worker without the key treats a missing value as on.
    let chapterPictures: Bool
}

/// The job for an Eclipsa Audio (IAMF) copy (D-309). It is its own worker job: the worker sees the `iamf` key and makes the
/// copy instead of an ordinary remux, so only what that path reads is sent.
private struct IAMFJob: Encodable {
    // Path of the input file.
    let source: String
    /// Where the copy goes: `<name>_IAMF.mp4`, reserved when the job is queued.
    let destination: String
    /// What the worker reads: how the sound is stored, whether a speaker-mix-only copy is allowed, and `agreed` only after the
    /// person accepted the notice for a copy that is not exact.
    let iamf: IAMFJobOptions
}

/// The `iamf` value of an IAMF job.
private struct IAMFJobOptions: Encodable {
    // "follow", "lossless" or "lossy" (Settings, Audio).
    let coding: String
    // Always Opus: there is no AAC choice (D-312).
    let lossy: String
    // Whether Atmos and DTS:X may be copied as a speaker mix only (Settings, Audio).
    let approximate: Bool
    // The track to convert, as the plan chose it, so the job matches what the person was shown.
    let track: Int?
    // True only after the person accepted the notice. Absent for an exact copy, which is only stated.
    let agreed: Bool?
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
    // Change this stream's Dolby Vision 7 to 8.1 (#582, D-429).
    let convert_dolby_vision_81: Bool
    // The person approved, for this file, losing a full second layer (FEL). Only true when the loss row was shown and agreed.
    let accept_fel_loss: Bool
}

// HDRChoices (the editable HDR selections) now lives in OptionApplicability.swift with the rule that resolves them (D-362).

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
    // The worker's Dolby Vision record: profile, and for profile 7 the second layer (el_type). Absent from an older worker.
    let dolbyVision: DolbyVisionFacts?

    /// The same facts in the form the pure rules read (OptionRules.hdrPlan).
    var facts: HDRFacts { HDRFacts(eligible: eligible, reasons: reasons, track: track, dolbyVision: dolbyVision) }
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
    // The one list lives in StereoChoice, which also decides which formats hold no picture (#476 d).
    static let audioOutputs = StereoChoice.soundOnlyList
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
    /// Also make an Eclipsa Audio (IAMF) copy: a separate file beside the output (D-309). Off until ticked.
    var iamf = false
    /// Put the Eclipsa Audio (IAMF) sound inside the movie as an extra track, last and never the default (D-309, #345). MP4 only.
    var iamfInMovie = false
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
    /// Where the file-wide "Add Dolby Vision" reaches: "main" or "every" (HDRAddScope). Nil follows the Settings choice;
    /// a file's own options copy this value (D-362).
    var hdrAddScope: String? = nil
    /// The scope in force: this one's own, or the Settings choice.
    var effectiveHDRAddScope: String { hdrAddScope ?? HDRAddScope.setting() }

    /// The HDR choices one video track really gets: the single rule (OptionRules.resolvedHDR) for the job, the row note and
    /// the per-track display. `videos` is the file's video list; the main video is the first.
    func resolvedHDR(for video: VideoHDRInspection, among videos: [VideoHDRInspection]) -> HDRChoices {
        OptionRules.resolvedHDR(fileWide: hdr, perTrack: hdrByStream[video.stream],
                                isMain: videos.first?.stream == video.stream, scope: effectiveHDRAddScope)
    }
    /// Chosen sound re-encodes by stream index (#512). Set per file only; a track not listed is kept.
    var reencodeByStream: [Int: ReencodeChoice] = [:]
    /// The channels of a recording that holds several, by number. Nil saves them all. Set per file only.
    var programmes: Set<Int>? = nil
    /// What an MKV declares for this file when it changes picture shape: "longest", "first" or "choose:N". Nil
    /// follows the setting. Set per file only.
    var pictureShape: String? = nil
    /// The Stereoscopic choice for this file (#447, D-287): nil or "auto" keeps the file's own 3D, otherwise one of
    /// "off", "left_right", "right_left", "top_bottom", "bottom_top". Set per file only; there is no app-wide setting.
    var stereoscopic: String? = nil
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
                     aac: aac, audioChanges: audioChanges, addALAC: addALAC, addFLAC: addFLAC, iamf: iamf, iamfInMovie: iamfInMovie,
                     speakerFallback: effectiveSpeakerFallback, overwrite: overwrite,
                     trashSource: trashSourceAfterExport, package: package, lookup: lookup,
                     catalogArtwork: catalogArtwork, musicLookup: musicLookup, trickplay: trickplay,
                     hdrAddScope: effectiveHDRAddScope)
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
        if !sent.iamf { copy.iamf = false } // no IAMF copy possible for this file, or a trimmed one
        if !sent.iamfInMovie { copy.iamfInMovie = false } // as above, or not an MP4 output
        if !sent.overwrite { copy.overwrite = false } // not a same-format, untrimmed file
        if !sent.trashSource { copy.trashSourceAfterExport = false } // trimmed, or already replaced
        if !sent.package { copy.package = false } // trimmed
        if !sent.lookup { copy.lookup = false } // needs the package
        if !sent.catalogArtwork { copy.catalogArtwork = false } // needs the lookup
        if !sent.musicLookup { copy.musicLookup = false } // not an audio output
        if !sent.trickplay { copy.trickplay = false } // no moving video, or no package
        if reencodesSound(for: info) { copy.overwrite = false; copy.trashSourceAfterExport = false } // a new file only
        // Return the adjusted copy used for the job and the row summary.
        return copy
    }

    /// Intersect requested HDR changes with each track’s verified eligibility. `approvedFullLayer` holds the track numbers whose
    /// full-second-layer loss the person was shown and agreed to; without it `accept_fel_loss` stays false and the worker stops.
    func hdrJobs(for info: QueueInspection, approvedFullLayer: Set<Int> = []) -> [HDRStreamJob] {
        // Walk each inspected video stream; compactMap drops the streams that need no HDR change (nil).
        info.videoHdr.compactMap { video in
            // This stream's own choices if set, otherwise the file-wide ones, with "add" reaching the main video only unless the scope says every.
            let choices = resolvedHDR(for: video, among: info.videoHdr)
            // The one rule that combines the choices with what the worker found possible.
            let plan = OptionRules.hdrPlan(facts: video.facts, choices: choices)
            // Nothing to do for this stream: return nil so compactMap leaves it out.
            guard !plan.isEmpty else { return nil }
            // One operation record for the worker, with the verified choices.
            return HDRStreamJob(stream: video.stream, generate_dolby_vision: plan.generate,
                                strip_dolby_vision: plan.stripDolbyVision, strip_hdr10plus: plan.stripHDR10Plus,
                                convert_dolby_vision_81: plan.convertTo81,
                                accept_fel_loss: (plan.convertTo81 || plan.stripDolbyVision) && plan.losesFullLayer && approvedFullLayer.contains(video.track))
        }
    }

    /// The loss rows for tracks whose full Dolby Vision second layer would be lost (changing 7 to 8.1, or removing Dolby Vision
    /// from a profile 7 film). Same gates as the job: none for audio, whole-file copies or MKV with caption extraction (#582).
    func fullLayerLosses(for info: QueueInspection) -> [LossItem] {
        let applied = effective(for: info)
        let cea = applied.includeSubtitles ? (applied.cea608 || applied.cea708) : false
        if applied.isAudio || info.copiesWhole(applied.format) || (applied.format == "MKV" && cea) { return [] }
        return info.videoHdr.compactMap { video in
            let plan = OptionRules.hdrPlan(facts: video.facts, choices: resolvedHDR(for: video, among: info.videoHdr))
            guard plan.losesFullLayer else { return nil }
            return OptionRules.fullLayerLoss(track: video.track, converting: plan.convertTo81, identified: video.facts.elType != nil)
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
            // With more than one video track the label names the track, for example "DV 8.1 from HDR10 (track 2)".
            let trackName: String = {
                guard info.videoHdr.count > 1, let video = info.videoHdr.first(where: { $0.stream == job.stream }) else { return "" }
                return " (track \(video.track))"
            }()
            // Dolby Vision profile 8.1 built from HDR10+ dynamic metadata.
            if job.generate_dolby_vision == "hdr10plus" { parts.append("DV 8.1 from HDR10+" + trackName) }
            // Dolby Vision profile 8.1 built from plain HDR10.
            if job.generate_dolby_vision == "hdr10" { parts.append("DV 8.1 from HDR10" + trackName) }
            // Dolby Vision 7 changed to 8.1 (#582).
            if job.convert_dolby_vision_81 { parts.append("DV 7 to 8.1" + trackName) }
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

    /// The sheet's note when Dolby Vision will be added to two or more video tracks of this file (D-362), or nil.
    func dolbyVisionManyTracksNote(for info: QueueInspection) -> String? {
        // How many tracks will really get Dolby Vision.
        let count = hdrJobs(for: info).filter { $0.generate_dolby_vision != nil }.count
        guard count >= 2 else { return nil }
        return "Dolby Vision will be added to \(count) video tracks. The video is read once for all of them, then each track is rewritten and checked on its own, so the job takes longer. Each extra track adds time."
    }

    /// Explain why a requested change of Dolby Vision 7 to 8.1 will be skipped for this file (the worker's own reason is quoted).
    func skippedDolbyVision81Note(for info: QueueInspection) -> String? {
        let skipped = info.videoHdr.compactMap { video -> String? in
            guard resolvedHDR(for: video, among: info.videoHdr).dolbyVision7To81, !video.eligible.contains("dv-to-81") else { return nil }
            return video.reasons["dv-to-81"] ?? "The source does not support the selected conversion."
        }
        guard !skipped.isEmpty else { return nil }
        let detail = Set(skipped).count == 1 ? skipped[0] : "See the per-track options for details."
        let tracks = info.videoHdr.count > 1 ? " on \(skipped.count) video \(skipped.count == 1 ? "track" : "tracks")" : ""
        return "Change Dolby Vision 7 to 8.1 skipped\(tracks). \(detail)"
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
            // This stream's choices, resolved by the same rule as the job.
            let choices = resolvedHDR(for: video, among: info.videoHdr)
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
            if reason == "This video already has Dolby Vision." { return "Dolby Vision already present." }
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
        let tracks = info.videoHdr.count > 1 ? " on \(skipped.count) video \(skipped.count == 1 ? "track" : "tracks")" : ""
        // Final one-line note.
        return "Add Dolby Vision skipped\(tracks). \(detail)"
    }

    /// The re-encodes that apply to this output: none for audio outputs and whole copies.
    func reencodes(for info: QueueInspection) -> (tracks: [ReencodeTrack], choices: [Int: ReencodeChoice]) {
        guard AudioReencode.formats.contains(format), !info.copiesWhole(format) else { return ([], [:]) }
        return (info.audioReencode?.value ?? [], reencodeByStream)
    }

    /// Whether any sound track will be re-encoded. Then the original is never replaced or moved (as for a trim, D-156).
    func reencodesSound(for info: QueueInspection) -> Bool {
        let chosen = reencodes(for: info)
        return !AudioReencode.jobs(chosen.tracks, chosen.choices).isEmpty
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
            var environment = FFmpegChoiceSetting.workerBase()
            // ...and add the version line so the worker can put it in its own logs.
            environment["MEEDYA_APP_VERSION"] = appVersionDetail
            // The second-eye check switch (D-298).
            environment.merge(RemoteSecondViewSetting.environment) { _, new in new }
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

/// The "Web optimised" / "Not web optimised" badge the worker reports for an MP4, M4A, M4V or MOV file (read-only: no file is changed).
///
/// "Web optimised" (also called fast start or stream friendly) means the file's index is at the start, so it can begin playing
/// while it is still downloading. The worker reads only the top-level box headers to decide. The Remuxing tab gets it inside the
/// queue inspection (key `webOptimised`); the Joining tab asks for it with `--web-optimised`. Files where it does not apply
/// (fragmented MP4, other containers, unreadable) get no badge here; the Properties tab row says why.
private struct WebOptimisedBadge: Decodable, Equatable {
    /// "yes" or "no".
    let state: String
    /// The words on the badge: "Web optimised" or "Not web optimised".
    let text: String
    /// One plain sentence for the tooltip and VoiceOver.
    let explain: String

    /// Asks the worker for one file's badge. Nil means no badge applies or the worker could not answer.
    static func read(_ source: URL, script: URL) async -> WebOptimisedBadge? {
        // Run off the main actor so waiting for the worker never freezes the window.
        await Task.detached {
            // The worker is a child process of the system Python 3.
            let worker = Process()
            // Its standard output comes back through this pipe.
            let pipe = Pipe()
            // The system Python 3, so no user install is needed.
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B: no .pyc files; -X faulthandler: traceback on a crash; then the script and its mode flag.
            worker.arguments = ["-B", "-X", "faulthandler", script.path, "--web-optimised", source.path]
            // The app's own environment for the worker.
            worker.environment = FFmpegChoiceSetting.workerBase()
            // Capture the answer.
            worker.standardOutput = pipe
            // Discard error output.
            worker.standardError = FileHandle.nullDevice
            do {
                // Start the worker.
                try worker.run()
            } catch {
                // Could not start: no badge.
                return nil
            }
            // A stalled volume must not block the later clips: stop the worker after 10 seconds (no badge then).
            DispatchQueue.global().asyncAfter(deadline: .now() + 10) { if worker.isRunning { worker.terminate() } }
            // Close our copy of the write end so reading reaches end-of-file when the worker exits.
            try? pipe.fileHandleForWriting.close()
            // Everything the worker printed.
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            // Reap the process.
            worker.waitUntilExit()
            // A failed worker gives no badge.
            guard worker.terminationStatus == 0 else { return nil }
            // The worker prints null when no badge applies, which fails to decode as a badge and so gives nil.
            return try? JSONDecoder().decode(WebOptimisedBadge.self, from: data)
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
        var environment = FFmpegChoiceSetting.workerBase()
        // ...and pass the app version to the worker.
        environment["MEEDYA_APP_VERSION"] = appVersionDetail
        // The second-eye check switch (D-298).
        environment.merge(RemoteSecondViewSetting.environment) { _, new in new }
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
        /// The details this choice cannot keep, which the person agrees to (or not) before it is used (D-113, D-486). Absent from an
        /// older worker, which put them all in the join's own list.
        let losses: Lenient<[LossItem]>?
        /// The drifts above the person's limit this answer would leave, each with its figure (D-497). Absent from an older worker, and when none.
        let drift: Lenient<[JoinSoundDrift.Item]>?
    }

    /// One differing output track and the answers offered for it (D-487, D-494). Absent from an older worker.
    struct TrackChoice: Decodable {
        // The joined file's track number, counted from 1 (the key of `convertAudioTracks`).
        let output: Int
        // The track's name for the box, for example "Audio track 2 · English · 5.1".
        let label: String
        // The answers for this track, in the worker's order; each carries the number that goes into the job.
        let options: [Option]
        // The reasons other answers are not offered, each starting "Not offered: ".
        let notOffered: [String]?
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
    /// One entry for each output track whose sound differs; two or more make the box ask once for each track (D-487). Absent from an older worker.
    let tracks: Lenient<[TrackChoice]>?
    /// The stereo tracks that hold folded-in surround and would get more speakers (clip, track and kind), for the speaker question (D-488).
    let matrixStereo: [String]?
    /// The plain words for a join that cannot be made, grouped so each reason is said once: a short `summary` for the status line and the
    /// `report` lines for the Run Log (D-512). Absent from an older worker, which gets the earlier flat list.
    struct Refusal: Decodable {
        let summary: String
        let report: [String]
    }
    let refusal: Lenient<Refusal>?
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
    /// Drifts above the person's limit of a join that needs no conversion, with the choice and limit used (D-497). Absent unless there are some.
    let drift: Lenient<JoinSoundDrift.Offer>?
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

    /// Builds the box. Inputs: the worker's choices, the reasons other choices are not offered (plain sentences, may be empty) and the
    /// Setting's text that chooses which radio is on first (D-487).
    init(_ choices: [JoinCheck.Option], notOffered: [String] = [], preselect: String? = nil) {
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
            // VoiceOver reads the title, then the summary and detail as the hint; sighted people get the detail as a tooltip.
            radio.setAccessibilityLabel(choice.title + (choice.recommended ? ", recommended" : ""))
            radio.setAccessibilityHelp(choice.summary + " " + choice.detail)
            radio.toolTip = choice.detail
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
        // The choices that are not offered, and why, so a missing answer is never a mystery (D-486).
        if !notOffered.isEmpty {
            // Heading, small and bold.
            let heading = NSTextField(labelWithString: "Not offered:")
            heading.font = .boldSystemFont(ofSize: NSFont.smallSystemFontSize)
            // One wrapping, grey line per reason.
            let reasons = NSTextField(wrappingLabelWithString: notOffered.map { "• " + $0 }.joined(separator: "\n"))
            reasons.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
            reasons.textColor = .secondaryLabelColor
            reasons.preferredMaxLayoutWidth = width
            reasons.widthAnchor.constraint(equalToConstant: width).isActive = true
            // VoiceOver says what the block is.
            reasons.setAccessibilityLabel("Choices that are not offered, and why")
            stack.addArrangedSubview(heading)
            stack.addArrangedSubview(reasons)
        }
        // NSAlert needs an explicit size for an accessory view: use the size the content wants.
        stack.setFrameSize(stack.fittingSize)
        // Switch on the answer the Setting asks for when it is offered, otherwise the recommended one, otherwise the first.
        let first = JoinAudioChoice.preselectedIndex(references: choices.map(\.reference),
                                                     recommended: choices.firstIndex { $0.recommended }, setting: preselect)
        radios[first].state = .on
        // Alert headline.
        alert.messageText = "Choose how to join the audio"
        // Reassurance: pictures are unchanged and originals are never modified; where the pre-selected answer comes from.
        alert.informativeText = "The audio formats differ. Converting them changes no picture, and your original files "
            + "are not changed. Which answer is selected first is chosen in Settings, Trimming and Joining."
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
        // Return approves only the choice the worker recommends, even when a Setting selected another one first.
        // "\r" is Return: only the least-loss option may be approved by Return.
        action.keyEquivalent = selected.recommended ? "\r" : ""
        // Re-lay out the alert, because the button title length may have changed.
        alert.layout()
    }
}

/// The box for two or more differing sound tracks: one menu for each track, "Convert this track to:", with that track's own answers,
/// the detail of the selected answer and the reasons other answers are not offered (D-487, D-494). Tall boxes scroll.
@MainActor
private final class TrackConversionPrompt: NSObject {
    // The AppKit alert window that holds the menus.
    let alert = NSAlert()
    // The differing tracks, in the worker's order.
    private let tracks: [JoinCheck.TrackChoice]
    // One menu for each track, in the same order.
    private var menus: [NSPopUpButton] = []
    // One wrapping label for each track that shows the detail of the selected answer.
    private var details: [NSTextField] = []
    // The alert's action button.
    private var action = NSButton()

    /// The answer selected in each menu, in the track order.
    var selections: [(track: JoinCheck.TrackChoice, option: JoinCheck.Option)] {
        // Each track with the option its menu is on (the first when none is).
        tracks.indices.map { (tracks[$0], tracks[$0].options[max(0, menus[$0].indexOfSelectedItem)]) }
    }

    /// Builds the box. Inputs: the differing tracks (each with at least one answer) and the Setting's text that chooses the answer selected
    /// first in each menu (D-492). Nothing is converted until the person presses the action button.
    init(_ tracks: [JoinCheck.TrackChoice], preselect: String?) {
        // Keep the tracks.
        self.tracks = tracks
        // NSObject must be initialised before `self` can be used.
        super.init()
        // Width of the content in points.
        let width: CGFloat = 480
        // The rows, top to bottom.
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        // A line that says what the box is.
        let heading = NSTextField(wrappingLabelWithString: "The sound differs on \(tracks.count) tracks. Choose what each one becomes.")
        heading.font = .boldSystemFont(ofSize: NSFont.systemFontSize)
        heading.preferredMaxLayoutWidth = width
        heading.widthAnchor.constraint(equalToConstant: width).isActive = true
        stack.addArrangedSubview(heading)
        // One block for each track.
        for track in tracks {
            // The track's name.
            let name = NSTextField(wrappingLabelWithString: track.label)
            name.font = .boldSystemFont(ofSize: NSFont.systemFontSize)
            name.preferredMaxLayoutWidth = width
            name.widthAnchor.constraint(equalToConstant: width).isActive = true
            // The menu: the worker's titles, "(Recommended)" on its choice.
            let menu = NSPopUpButton(frame: .zero, pullsDown: false)
            menu.addItems(withTitles: track.options.map { $0.title + ($0.recommended ? "  (Recommended)" : "") })
            // The Setting chooses which one is on first; otherwise the worker's recommendation.
            menu.selectItem(at: JoinAudioChoice.preselectedIndex(references: track.options.map(\.reference),
                                                                recommended: track.options.firstIndex { $0.recommended }, setting: preselect))
            menu.target = self
            menu.action = #selector(changed)
            menu.widthAnchor.constraint(equalToConstant: width - 22).isActive = true
            // VoiceOver says which track the menu is for; the help is the detail of the selected answer (kept up to date in `changed`).
            menu.setAccessibilityLabel(JoinAudioChoice.menuLabel(for: track.label))
            menus.append(menu)
            // The row: a caption and the menu.
            let caption = NSTextField(labelWithString: "Convert this track to:")
            caption.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
            let row = NSStackView(views: [caption, menu])
            row.orientation = .horizontal
            row.spacing = 6
            // The detail of the selected answer, grey and wrapping.
            let detail = NSTextField(wrappingLabelWithString: "")
            detail.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
            detail.textColor = .secondaryLabelColor
            detail.preferredMaxLayoutWidth = width - 22
            detail.widthAnchor.constraint(equalToConstant: width - 22).isActive = true
            details.append(detail)
            // Indented under the track's name.
            let indented = NSStackView(views: [row, detail])
            indented.orientation = .vertical
            indented.alignment = .leading
            indented.spacing = 4
            indented.edgeInsets = NSEdgeInsets(top: 0, left: 22, bottom: 0, right: 0)
            stack.addArrangedSubview(name)
            stack.addArrangedSubview(indented)
            // Why other answers are missing for this track.
            let reasons = JoinAudioChoice.notOffered(from: track.notOffered ?? [])
            if !reasons.isEmpty {
                let missing = NSTextField(wrappingLabelWithString: "Not offered: " + reasons.joined(separator: " "))
                missing.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
                missing.textColor = .secondaryLabelColor
                missing.preferredMaxLayoutWidth = width - 22
                missing.widthAnchor.constraint(equalToConstant: width - 22).isActive = true
                missing.setAccessibilityLabel("Answers not offered for \(track.label), and why")
                indented.addArrangedSubview(missing)
            }
        }
        // Fill in each detail (and the menus' help) before the size is measured.
        refreshDetails()
        // The content size the rows want.
        stack.setFrameSize(stack.fittingSize)
        // A tall box scrolls: no more than 60% of the screen's usable height (a screen is not always known, so fall back to 500 points).
        let limit = (NSScreen.main?.visibleFrame.height ?? 833) * 0.6
        let content = stack.fittingSize
        if content.height > limit {
            // The scroll view holds the rows.
            let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: width + 20, height: limit))
            scroll.hasVerticalScroller = true
            scroll.drawsBackground = false
            scroll.documentView = stack
            scroll.setAccessibilityLabel("Audio tracks to convert")
            alert.accessoryView = scroll
        } else {
            // It fits: no scrolling.
            alert.accessoryView = stack
        }
        alert.messageText = "Choose how to join the audio"
        alert.informativeText = "The audio formats differ. Converting them changes no picture, and your original files "
            + "are not changed. Which answer is selected first is chosen in Settings, Trimming and Joining."
        action = alert.addButton(withTitle: "Convert")
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // Return's rule for the first selection.
        changed()
    }

    /// Writes each menu's selected answer into its detail label, tooltip and VoiceOver help.
    private func refreshDetails() {
        for (index, track) in tracks.enumerated() {
            // The selected answer.
            let option = track.options[max(0, menus[index].indexOfSelectedItem)]
            // Its summary and detail.
            let text = option.summary + "\n" + option.detail
            details[index].stringValue = text
            menus[index].toolTip = option.detail
            menus[index].setAccessibilityHelp(text)
        }
    }

    /// Target of every menu (and called once from init): updates the details and gives Return only to a box whose every menu is on the recommended answer.
    @objc private func changed() {
        // The details follow the selection.
        refreshDetails()
        // "\r" is Return: only when every track is on the worker's recommended answer, never on one a Setting selected.
        let recommended = tracks.map { $0.options.firstIndex { $0.recommended } }
        action.keyEquivalent = JoinAudioChoice.returnApproves(selected: menus.map(\.indexOfSelectedItem), recommended: recommended) ? "\r" : ""
        // Re-lay out the alert, because a detail's length may have changed.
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

/// The worker's answer about hiding the black bars for the whole film: `ok`, or the plain reason it cannot be done.
struct HideBarsInfo: Decodable {
    // True when a crop may be written into the new file.
    let ok: Bool
    // The plain-English reason when it cannot (absent when ok).
    let reason: String?
    // The video track the change is about, as people count it (the first video is track 1); absent from an older worker.
    let track: Int?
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
    /// Sound tracks that can be re-encoded (#512). Absent from an older worker.
    let audioReencode: Lenient<[ReencodeTrack]>?
    /// What each audio output would not carry over.
    let leftOut: [String: [String]]?
    /// Formats that macOS writes as a complete copy, for files with Apple spatial audio.
    let appleCopy: [String]?
    /// The "Web optimised" badge for an MP4, M4A, M4V or MOV file (read-only). Nil for other files and for an older worker.
    let webOptimised: Lenient<WebOptimisedBadge>?
    /// What "Hide the black bars for the whole film" would do for this file (D-465): present only while the Setting is on and the
    /// file has video. Absent from an older worker.
    let hideBars: Lenient<HideBarsInfo>?
    /// What "Add Dolby Vision picture-area data (Level 5)" would do for this file (D-466): present only while the Setting is on and the file
    /// has video. Same shape as `hideBars`. Absent from an older worker.
    let dvLevel5: Lenient<HideBarsInfo>?
    /// What "Add picture-shape flags (AFD)" would do for this file (D-467): present only while the Setting is on and the file has video.
    /// Same shape as `hideBars`. Absent from an older worker.
    let afd: Lenient<HideBarsInfo>?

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
    /// What the worker says about the file's 3D and about each Stereoscopic choice per format (#447). Absent from an older worker.
    let stereo: Lenient<StereoInfo>?
    /// The same inspection read for the option rules (OptionRules, #388). Not part of the worker's JSON: the app fills it
    /// in right after decoding, so it is nil only for an inspection built some other way.
    var facts: OptionFacts? = nil
    /// The Eclipsa Audio (IAMF) settings the worker was started with for this inspection. They decide what the plan says (exact or
    /// a loss), so a plan made under other settings is not trusted at queue time (#502). Nil for a record made without them.
    var iamfSettings: [String: String]? = nil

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
                set: { choices.set(key, to: $0) }) // one rule keeps "change 7 to 8.1" and add/remove Dolby Vision apart (D-429)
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

    /// Five toggles: Dolby Vision from HDR10+, from HDR10, change 7 to 8.1, remove Dolby Vision, remove HDR10+. The change and the
    /// three other Dolby Vision choices turn each other off.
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
            // Change Dolby Vision profile 7 to 8.1 (#582, D-429): off by default; needs dovi_tool. The greyed reason is the worker's own.
            Toggle("Change Dolby Vision 7 to 8.1", isOn: checked(\.dolbyVision7To81, "dv-to-81"))
                .disabled(!available("dv-to-81"))
                .help(reason("dv-to-81") ?? "Rewrites a Dolby Vision 7 video's Dolby Vision data to profile 8.1, which most players and phones can play. The picture is not re-encoded and your original file is not changed. A video with a minimal second layer loses nothing you can see; a full second layer loses its extra detail, and you are asked to agree to that for each file. Cannot be combined with adding or removing Dolby Vision. Needs dovi_tool.")
            // Optional caption.
            line("dv-to-81")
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

/// The words of the Advanced… button's tooltip, kept in one place so the row and the right-click menu agree (and tests can read them).
enum AdvancedHelp {
    /// What Advanced does, in plain words.
    static let tooltip = "Goes through every choice for this file only, one question at a time, then starts straight away. It does not use the options here and cannot be queued."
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
    /// The "Add Dolby Vision to" picker of the Batch Defaults panel: nil hides it (no file has two video tracks).
    var addScopeOffer: BatchApplicability? = nil
    // The Settings choice, read through the saved setting so this view redraws when Settings changes it (#546 item 5).
    @AppStorage(HDRAddScope.key) private var settingScope = HDRAddScope.main

    /// True when a requested Dolby Vision conversion needs dovi_tool (and hdr10plus_tool for the HDR10+ route) and one is not installed; drives the missing-tools note.
    private var hdrToolsMissing: Bool {
        // HDR10+ route: needs both tools.
        (mediaTypes.contains("hdr-dv-from-hdr10plus")
            && !(mediaTypes.contains("tool-dovi_tool") && mediaTypes.contains("tool-hdr10plus_tool")))
            // HDR10 route: needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-from-hdr10") && !mediaTypes.contains("tool-dovi_tool"))
            // Changing 7 to 8.1 needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-to-81") && !mediaTypes.contains("tool-dovi_tool"))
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
                // A separate IAMF copy of the best surround track, when the file has one (D-309).
                option("Also make an Eclipsa Audio (IAMF) copy", \.iamf, .iamf,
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
                // A separate Eclipsa Audio (IAMF) copy of the best surround track (D-309); shown greyed with the reason when it cannot be made.
                option("Also make an Eclipsa Audio (IAMF) copy", \.iamf, .iamf,
                       help: "Also make a separate Eclipsa Audio (IAMF) copy of the best surround track, saved as the same name with _IAMF.mp4. The normal output is made as usual and the original is never changed. A copy that is not exact is shown to you first.")
                // The IAMF sound inside the movie (D-309, #345): off by default, MP4 only, greyed with the reason for MKV and MOV.
                option("Put the Eclipsa Audio (IAMF) sound inside the movie as an extra track", \.iamfInMovie, .iamfInMovie,
                       help: "Add the Eclipsa Audio (IAMF) sound to the new MP4 as an extra track, after the normal sound and never the default, so players that cannot use it play the movie as usual. The separate IAMF copy above stays a separate file. The original is never changed, and a new file is always made. A copy that is not exact is shown to you first.")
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

/// The set-up of a join: what the Joining tab held when it was checked.
private struct JoinSetup {
    // The clips, in order.
    let clips: [JoinClip]
    // Start and End typed for each clip, and the unit they were typed in.
    let ranges: [UUID: ClipRange]
    let unit: String
    // The Auro-3D tracks the person chose.
    let auro: [UUID: [Int: String]]
    // Output format, chosen folder (nil: beside the first clip) and typed name.
    let format: String
    let folder: URL?
    let typedName: String?
    // What the check said about the join, repeated in the Run Log when a queued join runs.
    let notes: [String]
    // The Auro "protect tracks that cannot be checked" setting as it was when the join was added, so a change made
    // while the job waits does not alter it (D-315, #506).
    let protectsUnchecked: Bool
}

/// The set-up of a metadata save: the tags as read, the changes made to them, and the frozen request.
private struct MetadataSetup {
    let document: MetadataDocument
    let fields: [String: String]
    let tracks: [String: String]
    let trackProperties: [String: [String: String]]
    let custom: [String: String]
    let marks: [String: String]
    // The JSON the worker is given; it holds the revision of the file that was read, so a changed file is refused.
    let edits: String
    // The Auro "protect tracks that cannot be checked" setting as it was when the job was added (D-315, #506).
    let protectsUnchecked: Bool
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
    /// The unit ("time" or "frames") that section was typed in, so a restore never reads it in another unit (#440).
    var trimUnit = ""
    /// The name the job was queued with, and the one typed for it, if any.
    var outputName = ""
    var typedName: String? = nil
    /// What the person said about stopping a running Time Machine backup for this job (D-342); nil until asked.
    var timeMachineAnswer: TimeMachineAnswer? = nil
    /// What kind of work the job is (D-313): the queue holds every kind in one list.
    var jobKind = QueueJobKind.remux
    /// Every clip of a join, in order; `source` is the first one. Empty for the other kinds.
    var joinInputs: [URL] = []
    /// The Joining tab as it was when the join was prepared, to check it again before it runs.
    var joinSetup: JoinSetup? = nil
    /// The chapters edited for this remux, given back with the file if the job returns to the list.
    var chapters: ChapterDocument? = nil
    /// For a job read back from the saved queue: the chapter-picture folder its request names (its chapters are not kept).
    var restoredPictureFolder: URL? = nil
    /// The chapter-picture folder this job needs, from its chapters or, after a restart, from the saved request.
    var pictureFolder: URL? { ChapterPictureFolder.folder(of: chapters) ?? restoredPictureFolder }
    /// The per-file choice about chapter pictures made in the chapter editor (nil: none made, the setting applies), given back with the file.
    var chapterPictures: Bool? = nil
    /// A queued metadata save: what the editor held, and the edits as the worker reads them.
    var metadataSetup: MetadataSetup? = nil
    /// The Auro-3D "protect tracks that cannot be checked" setting as it was when the job was added, so changing the
    /// setting while the job waits does not change the job (#506). Joins and metadata saves also hold it in their set-up.
    var protectsUncheckedFrozen = AudioSettings.protectsUnchecked
    /// The Opus quality and the AAC encoder and quality as they were when the job was added, so changing Settings while the
    /// job waits does not change it (D-400). Nil for a job read back from an older saved queue: it reads them when it runs.
    var frozenAudio: FrozenAudio? = AudioSettings.frozenNow
    /// For a job read back from the saved queue: the metadata edits as the worker reads them (the set-up itself is not kept).
    var savedEdits: String? = nil
    /// For a job read back from the saved queue (D-315): the record it came from, with the file facts it was saved with. The
    /// job is checked against them again just before it runs, and it cannot be edited, because the screens it was set up on are gone.
    var savedRecord: SavedJob? = nil
    /// Whether the job was read back from the saved queue.
    var restored: Bool { savedRecord != nil }
    /// The metadata edits the worker is given, from the set-up or from the saved queue.
    var workerEdits: String? { metadataSetup?.edits ?? savedEdits }
    /// The Auro setting the worker is given: the one frozen when the job was added.
    var protects: Bool { joinSetup?.protectsUnchecked ?? metadataSetup?.protectsUnchecked ?? protectsUncheckedFrozen }
    /// The word for the kind in the Run Log banner.
    var kind: String { jobKind.bannerWord }
    /// Every file the job reads.
    var inputs: [URL] { jobKind == .join ? joinInputs : [source] }
    /// What the job reads, and what it moves to the Trash or replaces, for the clash and order rules.
    var files: QueueFiles {
        QueueFiles(inputs: inputs, removes: trashesSourceAfterExport || replacesOriginal ? [source] : [])
    }
    /// The row's first line, and the same in words for VoiceOver.
    var rowTitle: String { jobKind.rowTitle(source: DiscRules.shownName(ofInput: source.path), clips: joinInputs.count, output: outputName) }
    var spokenTitle: String { rowTitle.replacingOccurrences(of: " → ", with: ", saved as ") }
    // Name shown in the queue: the file the job works on, or the new file's name for a join.
    var name: String { jobKind == .join || jobKind == .discSave ? outputName : source.lastPathComponent }
}

/// A waiting job as it is kept on disk and read back (D-315, D-387). Only what the worker needs to run it is kept; the screens
/// it was set up on are not, so a job read back cannot be edited, only run, moved or removed.
extension QueuedRemux {
    /// The record for the saved queue. The files' size and modified time are those seen when the job was added (`added`), never
    /// those at save time, so a file changed after it was added is still noticed after a restart (D-400). `facts` is read only
    /// when `added` is missing or does not match the job's files.
    func saved(added: [SavedFile]?, facts: FileFacts) -> SavedJob {
        // A job read back keeps the file facts it was saved with, so a file that changed meanwhile is still noticed.
        if var record = savedRecord {
            record.timeMachineAnswer = timeMachineAnswer?.rawValue
            // A job stopped for review and run again has new arguments; they must be the ones that are kept.
            record.arguments = arguments
            record.agreedCount = agreedCount
            return record
        }
        // The facts taken when the job was added; only if they do not fit the job's files are they read now.
        let seen = added.flatMap { $0.map(\.path) == inputs.map(\.path) ? $0 : nil } ?? inputs.map { facts.saved($0.path) }
        return SavedJob(kind: jobKind.rawValue, inputs: seen, folder: folder.path,
                 destinationKey: destinationKey, trashesSource: trashesSourceAfterExport, replacesOriginal: replacesOriginal,
                 settingsSummary: settingsSummary, arguments: arguments, agreedCount: agreedCount, outputName: outputName,
                 typedName: typedName, timeMachineAnswer: timeMachineAnswer?.rawValue, metadataEdits: workerEdits,
                 protectsUnchecked: protects, opusLevel: frozenAudio?.opusLevel, aacEncoder: frozenAudio?.aacEncoder,
                 aacLevel: frozenAudio?.aacLevel)
    }

    /// The job read back from a saved record. It is marked `restored`, so it is checked again when it runs.
    init(restoring record: SavedJob) {
        let urls = record.inputs.map { URL(fileURLWithPath: $0.path) }
        let kind = QueueJobKind(rawValue: record.kind) ?? .remux
        self.init(source: urls.first ?? URL(fileURLWithPath: "/"), folder: URL(fileURLWithPath: record.folder, isDirectory: true),
                  destinationKey: record.destinationKey, trashesSourceAfterExport: record.trashesSource,
                  settingsSummary: record.settingsSummary, arguments: record.arguments, agreedCount: record.agreedCount,
                  replacesOriginal: record.replacesOriginal, outputName: record.outputName, typedName: record.typedName,
                  timeMachineAnswer: record.timeMachineAnswer.flatMap(TimeMachineAnswer.init(rawValue:)),
                  jobKind: kind, joinInputs: kind == .join ? urls : [], protectsUncheckedFrozen: record.protectsUnchecked,
                  frozenAudio: FrozenAudio(record), savedEdits: record.metadataEdits, savedRecord: record)
        // The pictures its chapters use must survive: keep the folder on the job and tell the sweep it is in use.
        if let path = QueueRestore.pictureFolder(of: record) {
            restoredPictureFolder = URL(fileURLWithPath: path, isDirectory: true)
            ChapterPictureFolder.markOpen(named: restoredPictureFolder!.lastPathComponent)
        }
    }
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
    // The sound drifts above the limit that stopped a queued join for the person's answer (D-498); empty for every other review.
    var drift: [JoinSoundDrift.Item] = []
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
        // The "Made for headphones / fold-down" picker of a two-channel audio track (D-317), or nil.
        let mark: Mark?
    }

    /// The sound mark of one audio track, and what it may be changed to.
    struct Mark: Decodable {
        let value: String
        let choices: [Choice]
        let editable: Bool
        let note: String
    }

    /// One MeedyaMeta custom field (D-317). kind says which control edits it; "readonly" is only shown.
    struct CustomField: Decodable, Identifiable {
        let id: String
        let label: String
        let kind: String
        let value: String
        let editable: Bool
        let help: String
        let note: String
        let choices: [Choice]?
    }

    /// A collapsible group of custom fields.
    struct CustomSection: Decodable, Identifiable {
        let id: String
        let title: String
        let fields: [CustomField]
    }

    struct Custom: Decodable {
        let sections: [CustomSection]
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
    // The MeedyaMeta custom fields; nil for a file that is only shown.
    let meedyaMeta: Custom?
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
    // Changed MeedyaMeta fields and sound marks (D-317), or nil when none changed.
    let meedyaMeta: CustomEdits?

    struct CustomEdits: Encodable {
        let file: [String: String]
        let tracks: [String: String]
    }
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
// One case per tab of the main window; the raw string is stored as the last tab used.
private enum WorkflowTab: String {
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
    /// True when the question for the person may be asked in the app's sheet (D-305): only a remux job, a join or a queued Look Up & Tag that
    /// may look up a catalog. The by-hand lookups (Metadata, Advanced) stay system dialogs until #493, so they get no answer channel.
    static func asksInApp(arguments: [String]) -> Bool {
        // The same --batch strip as `applies`.
        let request = arguments.first == "--batch" ? Array(arguments.dropFirst()) : arguments
        // Only these two kinds of run reach the automatic lookup question.
        return applies(to: arguments) && (request.first == "--job" || request.first == "--join" || request.first == "--metadata-lookup")
    }

    /// Looks at the worker's command line and says whether this run may look up a catalog online, which decides whether the catalog password prompt may be needed. `--batch` is skipped first.
    static func applies(to arguments: [String]) -> Bool {
        // Strip a leading --batch so the real mode flag comes first.
        let request = arguments.first == "--batch" ? Array(arguments.dropFirst()) : arguments
        // The first remaining word says what kind of run it is.
        switch request.first {
        // A metadata run always may look up.
        case "--metadata", "--metadata-lookup":
            // Yes (the queued Look Up & Tag, D-401, looks up too).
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
    @Published fileprivate var chapterTarget: ChapterTarget? { didSet { syncClaims() } }
    @Published fileprivate var editedChapters: [URL: ChapterDocument] = [:]
    // The per-file choice "make pictures for chapters without one" from the chapter editor (D-370); absent means the setting. Not remembered for other files.
    @Published fileprivate var chapterPictureChoice: [URL: Bool] = [:]
    // For each file, the chapters whose automatic blank removal the person undid (D-394); not shown, so not published.
    fileprivate var blankMemories: [URL: BlankRemovalMemory] = [:]
    // The file whose metadata is shown on the Metadata tab.
    @Published fileprivate var metadataSource: URL?
    // Status line under the Metadata tab.
    @Published fileprivate var metadataStatus = ""
    // The worker's snapshot of the file's metadata.
    @Published fileprivate var metadataDocument: MetadataDocument?
    // Keep the draft here so switching tabs does not discard unsaved edits.
    fileprivate var metadataDraft = MetadataDraft() { didSet { scheduleClaimSync() } }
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
    // Each stage's state and the time left while a measurement runs (#525).
    @Published fileprivate var analysisProgress = AnalysisProgress()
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
    // The "Web optimised" badge of each joined clip's file (read-only; only files where it applies have one).
    @Published fileprivate var joinWebOptimised: [URL: WebOptimisedBadge] = [:]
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
    // A join is being checked for "Add to Queue" while a queue runs (D-315 point 7). The check runs in its own process
    // and touches neither the busy flags nor the running job's Run Log; the Joining tab is locked until it ends.
    @Published fileprivate var joinChecking = false
    // What that check said, for its dialogs and for the notes the queued join replays when it runs.
    private var joinCheckLines: [String] = []
    // The Metadata tab is reading a file in its own process while a queue runs.
    @Published fileprivate var metadataReading = false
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
    /// The file or folder the worker said (MEEDYA_SAVED, with this run's token) it had put in place during the latest run,
    /// or nil. A Stop that arrives after it came after the job finished (D-315, #506).
    private var savedByWorker: String?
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
    /// The worker's own log file for the job now running, read from its "Run log: <path>" line; nil until it says.
    fileprivate var workerLogPath: String? = nil
    // Whether the Run Log scrolls to follow new lines.
    @Published var followLog = true
    // Files in the Remux list.
    @Published private(set) var sources: [URL] = []
    // Waiting jobs keep their prepared destinations and settings even when defaults change.
    @Published private(set) fileprivate var pendingJobs: [QueuedRemux] = [] { didSet { scheduleClaimSync(); scheduleQueueSave() } }
    // The job running now.
    @Published private(set) fileprivate var activeJob: QueuedRemux? { didSet { scheduleClaimSync(); scheduleQueueSave() } }
    // The jobs of a single file's run that have not started yet; they are not in the waiting list, but their chapter pictures must stay (#553 item 2).
    private var aloneNext: [QueuedRemux] = []
    /// Jobs that stopped for a detail that was not on the agreed list, waiting for a person to look (D-113).
    @Published private(set) fileprivate var stoppedReviews: [StoppedReview] = [] { didSet { scheduleQueueSave() } }
    /// Files whose catalog lookup was held for review, to resolve once the run has finished (D-216).
    @Published private(set) fileprivate var heldLookups: [HeldLookup] = []
    /// The person chose to skip every uncertain file in the run in progress.
    private var catalogSkipAll = false
    /// The open "which catalog entry is this file?" question and where it stands (D-305). It lives here, not in the
    /// window, so closing and reopening the window shows it again.
    @Published private(set) fileprivate var catalogAsk = CatalogQuestionState()
    /// The write end of the running worker's input, kept open for answers; nil when no run asked for them.
    private var catalogAnswerHandle: FileHandle?
    /// The status line as it was before a question opened, put back when it closes.
    private var statusBeforeQuestion: String?
    /// The status line's words while a question is open.
    private static let questionStatus = "A lookup question is waiting for you"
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
    @Published private(set) fileprivate var finishedJobs: [FinishedJob] = [] { didSet { scheduleQueueSave() } }
    /// The job behind each failed row, so Put Back in Queue can bring it back as it was added (D-378).
    @Published private(set) fileprivate var failedJobShelf = FailedJobShelf<QueuedRemux>() { didSet { scheduleQueueSave() } }
    /// The worker's last "<step> failed: <reason>" line for the job now running; the failed row says why from it.
    fileprivate var lastFailedLine: String? = nil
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

    /// The union of what every inspected file contains (for example "video", "audio", "subtitle"); decides which option groups are worth showing.
    var mediaTypes: Set<String> {
        // flatMap flattens each file's capability list into one sequence; Set removes duplicates.
        Set(inspections.values.flatMap(\.capabilities))
    }
    /// What the Batch Defaults panel shows for each option (#388): every inspected file that follows the defaults is judged
    /// with the batch choices and format, and the option stays enabled when it applies to at least one of them. A file
    /// with its own options is judged on its own sheet, so it is left out unless every file has its own.
    /// Returns a closure rather than a value so the panel can ask about one option at a time while the file facts stay frozen at this moment.
    fileprivate func batchJudge() -> (RemuxOption) -> BatchApplicability {
        // One entry per listed file; a file still being inspected has no facts and is left out of the count by the rules.
        // Build one BatchFile per listed source so the pure rules in OptionRules need no access to the model.
        let files = sources.map { source in
            // usesDefaults is true when the file has no override; facts is nil while inspection is still running (Optional.map keeps nil as nil).
            BatchFile(name: source.lastPathComponent, usesDefaults: overrides[source] == nil,
                      // optionFacts summarises what the file contains; trimmed tells it a trim is set, which turns off options that need a whole-file copy.
                      facts: inspections[source].map { $0.optionFacts(trimmed: trimRange(source) != nil) })
        }
        // Snapshot the batch choices as a plain value so the returned closure does not keep reading live state.
        let choice = options.choice() // the batch choices, read once
        // Each option is judged when the panel asks for it, with the files and choices captured above.
        // $0 is the option being asked about; the rules say whether it applies to none, some or all of the files.
        return { OptionRules.batchApplicability(of: $0, files: files, choice: choice) }
    }
    /// Whether the batch panel offers "Add Dolby Vision to" and whether it is enabled (OptionRules.addScopeOffer, D-362).
    fileprivate func batchAddScopeOffer() -> BatchApplicability? {
        // Same file list as batchJudge: what each file says about its video tracks.
        let files = sources.map { source in
            BatchFile(name: source.lastPathComponent, usesDefaults: overrides[source] == nil,
                      facts: inspections[source].map { $0.optionFacts(trimmed: trimRange(source) != nil) })
        }
        return OptionRules.addScopeOffer(files: files)
    }
    /// Formats at least one listed file can have.
    /// Output formats that at least one listed file can have, in the order of MediaTypes.outputs; all formats when no file is inspected yet.
    fileprivate var batchFormats: [String] {
        // Union of the formats each inspected file can produce under the current batch options.
        let usable = Set(inspections.values.flatMap { $0.formats(for: options) })
        // With nothing inspected there is nothing to restrict, so show every format; otherwise keep only the usable ones, in canonical order.
        return inspections.isEmpty ? MediaTypes.outputs : MediaTypes.outputs.filter(usable.contains)
    }

    /// Give newly added files a format they can have. When every file is audio, change the batch.
    /// Called after files are added so a file the current format cannot hold is moved to one it can, instead of being left blocked.
    private func chooseUsableFormats(for added: [URL]) {
        // Look at each newly added file in turn.
        for url in added {
            // Judge audio by extension, lowercased because Finder names can be .FLAC or .Flac.
            let isAudio = MediaTypes.audio.contains(url.pathExtension.lowercased())
            // Video prefers MKV, which holds the most; audio prefers an audio format.
            // Candidate formats in preference order: audio files try audio formats first and fall back to MKV; video tries only MKV.
            let preferred = isAudio ? MediaTypes.audioOutputs + ["MKV"] : ["MKV"]
            // guard-else-continue skips files that need no change: video files are never switched to audio, files without facts or with their own sheet are left alone, and files the batch format already suits.
            guard !MediaTypes.video.contains(url.pathExtension.lowercased()),
                  // inspection facts; absent while inspection runs.
                  let info = inspections[url], overrides[url] == nil, info.blocker(for: options) != nil,
                  // Pick the first preferred format this file can have, else any format it can have; if none, the guard fails and the file stays blocked with its reason.
                  let format = preferred.first(where: info.formats(for: options).contains)
                    // Fallback: first format of any kind the file allows.
                    ?? info.formats(for: options).first else { continue }
            // Copy of the batch options with the new format, used to test whether every file could follow it.
            var choice = options
            // Try the candidate format on the copy.
            choice.format = format
            // The batch changes only when every listed file is audio. Videos are never switched to audio.
            // Change the whole batch only when every listed file is audio and each can take the new format.
            if sources.allSatisfy({ MediaTypes.audio.contains($0.pathExtension.lowercased())
                    && inspections[$0]?.formats(for: choice).contains(format) ?? false }) {
                // All files are audio and can use it, so switch the batch itself.
                options.format = format
            } else {
                // Otherwise give just this file its own options with the usable format, leaving the batch (and other files) alone.
                overrides[url] = choice
            }
        }
    }
    /// The size in bytes of an input file (0 when unknown), read once and remembered.
    /// Memoised so progress and time-left maths do not hit the disk on every refresh.
    private func sourceSize(_ url: URL) -> Double {
        // Return the remembered size when we already read it.
        if let known = sourceSizes[url] { return known }
        // Ask the file system for the size in bytes; try? turns a failure into nil, and ?? 0 makes unknown files count as zero bytes.
        let size = Double((try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0)
        // Remember it, including 0 for unreadable files (so a failed read is not retried every refresh).
        sourceSizes[url] = size
        // Return the freshly read size.
        return size
    }

    /// The bytes a job reads, for its weight in the overall progress bar.
    private func jobSize(_ job: QueuedRemux) -> Double { job.inputs.reduce(0) { $0 + sourceSize($1) } }

    /// Whether a waiting or running job reads, moves or replaces this file (D-326).
    private func queueFilesUse(_ file: URL) -> Bool {
        let key = QueueJobRules.key(file)
        return queuedFiles.contains { $0.inputs.contains { QueueJobRules.key($0) == key }
            || $0.removes.contains { QueueJobRules.key($0) == key } }
    }

    /// The files of the waiting jobs and of the running one, for the clash rule.
    private var queuedFiles: [QueueFiles] { (pendingJobs + (activeJob.map { [$0] } ?? [])).map(\.files) }
    /// The sizes of the running job's source and of those waiting, for the whole queue's time left.
    /// Bytes of the running job's source and the total of those waiting; nil unless a multi-job queue run is under way, so the whole-queue estimate is only shown when it makes sense.
    fileprivate var queueBytes: (current: Double, waiting: Double)? {
        // Needs a running job, at least one waiting job, and a queue run that counts the waiting ones.
        guard let activeJob, !pendingJobs.isEmpty, queueProgress?.includesWaitingJobs == true else { return nil }
        // current = running job's source size; waiting = sum over pending jobs (reduce adds each size onto a running total starting at 0).
        return (jobSize(activeJob), pendingJobs.reduce(0) { $0 + jobSize($1) })
    }

    /// "3 of 7 · file" for the job running in a queue run, or nil when no queue run is going.
    /// Text for the "job n of m" line in the progress area.
    fileprivate var queuePosition: String? {
        // Only queue runs that include waiting jobs have a position to show.
        guard let progress = queueProgress, progress.includesWaitingJobs, let job = activeJob else { return nil }
        // position() formats "n of m" from finished and waiting counts; the running file's name follows the middle dot.
        return QueueProgressMath.position(finished: progress.completed, waiting: pendingJobs.count) + " · " + job.name
    }

    /// Forget the finished jobs listed in the Queue tab.
    /// Empties the finished list; running and waiting jobs are untouched.
    func clearFinished() {
        finishedJobs = []
        // The failed jobs kept for Put Back in Queue go with their rows.
        failedJobShelf.releaseAll()
    }

    // MARK: The saved queue (D-315, D-387, issue #503)

    /// Where the queue is kept: this app's own folder in Application Support. Only the first open copy of the app uses it,
    /// so two copies never write one file.
    private static var savedQueueStore: QueueStore? {
        ThisCopy.number == 1 ? QueueStore(folder: InstanceSlots.supportFolder.appendingPathComponent("queue", isDirectory: true)) : nil
    }
    /// The store in use.
    private var queueStore: QueueStore? = Workflow.savedQueueStore
    /// False until the saved queue has been read, so a save never overwrites it before it has been looked at.
    private var savedQueueRead = false
    /// True when an unusable file could not be moved aside: nothing is written, so it is never overwritten.
    private var savedQueueBlocked = false
    /// The delayed write of the saved queue, replaced by each change so a burst of changes is written once.
    private var savedQueueWrite: Task<Void, Never>?
    /// What was said at launch about an unusable saved queue.
    @Published private(set) fileprivate var queueNotice: String?
    /// Whether a failed write has been said already.
    private var queueSaveFailureSaid = false
    /// True when the last write of the saved queue failed, so the quit question does not promise the jobs are kept (D-400).
    private var queueSaveFailed = false
    /// True while this copy has handed the queue to a copy that is opening in its place: it writes nothing more, so it can
    /// never save over the file the new copy has started to use (D-400).
    fileprivate private(set) var queueHandedOver = false
    /// The size and modified time of each job's files, taken once when the job was added and kept until it is added again (D-400).
    private var addedFacts: [UUID: [SavedFile]] = [:]

    /// Whether the waiting jobs are really being kept on disk, for the quit question: this is the first copy, the saved file
    /// was read and is not blocked, nothing has been handed over, and the last write worked (D-400).
    fileprivate var queueIsKept: Bool { queueStore != nil && savedQueueRead && !savedQueueBlocked && !queueHandedOver && !queueSaveFailed }

    /// Take the files' facts for every job not seen before, at the moment it is added. A job read back already holds its own.
    private func noteAddedFacts() {
        for job in pendingJobs + (activeJob.map { [$0] } ?? []) where addedFacts[job.id] == nil && !job.restored {
            // Looked at once, here; saving later uses these and never reads the disk for them again.
            addedFacts[job.id] = job.inputs.map { FileFacts.live.saved($0.path) }
        }
    }

    /// Stop writing the saved queue, after writing it one last time: a copy that is opening in place of this one reads the file
    /// next, and this copy must not write over what it saves (D-400).
    func handOverQueue() {
        saveQueueNow()
        // If that last write failed, this copy keeps writing (at quit) rather than going silent on a queue nobody else has.
        if !queueSaveFailed { queueHandedOver = true }
    }

    /// The hand-over did not happen (the other copy could not be opened): this copy keeps the queue again.
    func resumeQueue() {
        queueHandedOver = false
        saveQueueNow()
    }

    /// The details of a job stopped for review, as text for the saved queue (empty if they cannot be written).
    private static func encodedItems(_ items: [LossItem]) -> String {
        (try? JSONEncoder().encode(items)).flatMap { String(data: $0, encoding: .utf8) } ?? ""
    }

    /// The sound drifts of a queued join held for review, as text for the saved queue; nil when there are none or they cannot be written (D-498).
    private static func encodedDrift(_ drift: [JoinSoundDrift.Item]) -> String? {
        // Nothing to keep.
        guard !drift.isEmpty else { return nil }
        return (try? JSONEncoder().encode(drift)).flatMap { String(data: $0, encoding: .utf8) }
    }

    /// The sound drifts read back from the saved queue; none when the text is missing or cannot be read (D-498).
    private static func decodedDrift(_ text: String?) -> [JoinSoundDrift.Item] {
        guard let text, let found = try? JSONDecoder().decode([JoinSoundDrift.Item].self, from: Data(text.utf8)) else { return [] }
        return found
    }

    /// The details read back from the saved queue, or nil when the text cannot be read.
    private static func decodedItems(_ text: String) -> [LossItem]? {
        try? JSONDecoder().decode([LossItem].self, from: Data(text.utf8))
    }

    /// Read the saved queue back at launch (D-315). The waiting jobs come back waiting and never start by themselves. A job
    /// whose file is gone, or that clashes, comes back as a failed row with the reason; the job that was running at a quit or
    /// a crash comes back failed with Put Back in Queue (D-378). An unusable file is renamed beside itself, never deleted.
    func restoreSavedQueue() {
        guard !savedQueueRead else { return }
        savedQueueRead = true
        guard let store = queueStore else { return }
        switch store.load() {
        case .none:
            break
        case .ignored(let message, let keptAs):
            // A file that could not be moved aside is left alone: nothing is saved over it.
            if keptAs == nil { savedQueueBlocked = true }
            queueNotice = message
            appendToTranscript(message + "\n")
            status = message
        case .loaded(let queue):
            // Jobs added since the app opened (files opened at launch) count in the clash check too (D-400).
            let settled = QueueRestore.settle(queue, facts: .live, existing: queuedFiles, reserved: reservedDestinations)
            for record in settled.waiting {
                let job = QueuedRemux(restoring: record)
                reservedDestinations.insert(job.destinationKey)
                pendingJobs.append(job)
            }
            for failure in settled.failed {
                let job = QueuedRemux(restoring: failure.job)
                let row = FinishedJob(name: job.name, state: .failed, note: failure.sentence)
                finishedJobs.append(row)
                if failure.canPutBack { failedJobShelf.keep(job, forRow: row.id) }
            }
            // Jobs stopped for review come back for review; their file and pictures must still be there (D-400).
            var cameBack = 0
            for kept in queue.review ?? [] {
                cameBack += 1
                let job = QueuedRemux(restoring: kept.job)
                if let why = QueueRestore.keptProblem(kept.job, facts: .live) {
                    // Never dropped: the row says why it cannot be looked at.
                    finishedJobs.append(FinishedJob(name: job.name, state: .failed, note: why))
                } else if let items = Self.decodedItems(kept.items) {
                    // A job stopped for review holds no output name while it sits in the list (Run Again checks the name then).
                    stoppedReviews.append(StoppedReview(job: job, items: items, drift: Self.decodedDrift(kept.drift)))
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped, note: "Stopped for details to review. Nothing was saved."))
                } else {
                    // The list of details cannot be read: the job is not lost, it can go back in the queue.
                    let row = FinishedJob(name: job.name, state: .failed, note: "Failed. This job had stopped for details to review, but that list could not be read back. Put it back in the queue to run it again.")
                    finishedJobs.append(row)
                    failedJobShelf.keep(job, forRow: row.id)
                }
            }
            // Failed jobs that offered Put Back in Queue still offer it (D-400).
            for kept in queue.putBack ?? [] {
                cameBack += 1
                let job = QueuedRemux(restoring: kept.job)
                if let why = QueueRestore.keptProblem(kept.job, facts: .live) {
                    finishedJobs.append(FinishedJob(name: job.name, state: .failed, note: why))
                } else {
                    let row = FinishedJob(name: job.name, state: .failed, note: kept.note)
                    finishedJobs.append(row)
                    failedJobShelf.keep(job, forRow: row.id)
                }
            }
            if !settled.waiting.isEmpty || !settled.failed.isEmpty || cameBack > 0 {
                status = (settled.waiting.isEmpty ? "" : "\(settled.waiting.count) \(settled.waiting.count == 1 ? "job" : "jobs") from last time \(settled.waiting.count == 1 ? "is" : "are") waiting in the queue. Nothing starts until you press Run Queue. ")
                    + (settled.failed.isEmpty ? "" : "\(settled.failed.count) \(settled.failed.count == 1 ? "job" : "jobs") from last time could not be brought back: see Finished Jobs. ")
                    + (cameBack == 0 ? "" : "\(cameBack) \(cameBack == 1 ? "job that stopped or failed last time is" : "jobs that stopped or failed last time are") listed again; nothing runs until you choose.")
            }
        }
        // What came back is written again, in the current format.
        scheduleQueueSave()
    }

    /// Write the waiting jobs, and the one running, soon. Many changes close together are written once.
    private func scheduleQueueSave() {
        // A new job's files are looked at once, now, whatever happens to the save below (D-400).
        noteAddedFacts()
        guard savedQueueRead, !savedQueueBlocked, !queueHandedOver, queueStore != nil else { return }
        savedQueueWrite?.cancel()
        savedQueueWrite = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            self?.saveQueueNow()
        }
    }

    /// Write the saved queue now (also called as the app quits). A failed write is said in the Run Log, once.
    func saveQueueNow() {
        guard savedQueueRead, !savedQueueBlocked, !queueHandedOver, let store = queueStore else { return }
        savedQueueWrite?.cancel()
        let facts = FileFacts.live
        // Each job's files are the facts taken when it was added, not the disk as it is now (D-400).
        func record(_ job: QueuedRemux) -> SavedJob { job.saved(added: addedFacts[job.id], facts: facts) }
        do {
            // Jobs stopped for review, and failed jobs that offer Put Back, are kept too (D-400).
            let review = stoppedReviews.map { SavedReview(job: record($0.job), items: Self.encodedItems($0.items), drift: Self.encodedDrift($0.drift)) }
            let putBack = finishedJobs.compactMap { row in
                failedJobShelf.job(forRow: row.id).map { SavedPutBack(job: record($0), note: row.note) }
            }
            try store.save(waiting: pendingJobs.map(record), running: activeJob.map(record), review: review, putBack: putBack)
            queueSaveFailed = false
        } catch {
            queueSaveFailed = true
            if !queueSaveFailureSaid {
                queueSaveFailureSaid = true
                appendToTranscript("The waiting queue could not be saved, so it may be lost if the app closes: \(error.localizedDescription)\n")
            }
        }
    }

    /// Put a failed job back in the waiting list with the answers it was added with (D-350, D-378).
    /// The same clash check as a new job is made again; nothing runs until the person presses Run Queue.
    func putBackInQueue(row: UUID) {
        // Waiting jobs may be added while idle or beside a running queue (D-355).
        guard canChangeWaitingJobs, var job = failedJobShelf.job(forRow: row) else { return }
        // The jobs waiting now and the one running, with the output names they keep.
        let others = pendingJobs + (activeJob.map { [$0] } ?? [])
        // Every output name kept now counts, including those the Joining tab and the other screens reserved, so the
        // check is as strict as the one a new job gets.
        switch PutBack.decide(files: job.files, destinationKey: job.destinationKey,
                              existing: others.map(\.files), reservedKeys: reservedDestinations) {
        case .clash(let file):
            // The same words a refused new job gets.
            tellAboutQueueAdd(QueueJobRules.clashMessage(file))
            return
        case .nameTaken:
            tellAboutQueueAdd("Another waiting job already saves under the name \(job.outputName). Remove that job first, then put this one back.")
            return
        case .allowed:
            break
        }
        // The file may now be in use by another copy of the app or by an editor open on it, as for a new job.
        if let words = claimRefusal(claimWants(job)) {
            tellAboutQueueAdd(words)
            return
        }
        // Back at the end of the waiting list, its name kept again; the row no longer offers the button.
        reservedDestinations.insert(job.destinationKey)
        // Put back is adding it again: its files are looked at afresh (D-400), also for a job read back from the saved queue.
        addedFacts[job.id] = nil
        if let record = job.savedRecord { job.savedRecord?.inputs = record.inputs.map { FileFacts.live.saved($0.path) } }
        pendingJobs.append(job)
        failedJobShelf.release(row: row)
        // A queue is running: the bar and the "n of m" line count the longer queue.
        if queueRunning { updateQueueProgress() }
    }

    /// Parse the worker's MEEDYA_LEFTOVERS=<json> line and queue the folders it names for the person to decide on; folders already known (same path) are not added twice.
    fileprivate func noteLeftovers(_ line: String) {
        // Decode the JSON array after the "MEEDYA_LEFTOVERS=" prefix (dropFirst removes the prefix characters); a malformed line is ignored, not fatal.
        guard let found = try? JSONDecoder().decode([Leftover].self,
                                                    // The remainder of the line as UTF-8 bytes for the decoder.
                                                    from: Data(line.dropFirst("MEEDYA_LEFTOVERS=".count).utf8)) else { return }
        // where-clause filters out paths already waiting, so a second scan cannot duplicate alerts.
        for item in found where !leftovers.contains(where: { $0.path == item.path }) { leftovers.append(item) }
        // Start (or continue) the one presenter that asks about them.
        offerLeftoversSoon()
    }

    /// Ask about them once nothing is running and nothing else is being asked, one at a time, through one presenter, so that
    /// the questions cannot stack. Keeping is the default, and only the person's own click on "Move to Trash" trashes.
    private func offerLeftoversSoon() {
        // A presenter loop already runs; it will pick up the new items itself.
        guard !presentingLeftovers else { return }
        // Claim the presenter role before the Task starts so a second caller cannot slip in.
        presentingLeftovers = true
        // Run on the main actor (needed for NSAlert) without blocking the caller; the loop below waits politely.
        Task { @MainActor in
            // defer releases the claim however the loop ends, so a later scan can start a new presenter.
            defer { presentingLeftovers = false }
            // Handle items one at a time until none remain (items may be appended while we wait).
            while !leftovers.isEmpty {
                // Wait while any job runs or another alert holds the shared gate, polling once a second (1_000_000_000 ns); this is what keeps questions from stacking on top of each other.
                while running || !CompletionAlerts.gate.begin("leftover") { try? await Task.sleep(nanoseconds: 1_000_000_000) }
                // Take the oldest waiting folder.
                let item = leftovers.removeFirst()
                // NSAlert is AppKit's modal dialog.
                let alert = NSAlert()
                // Headline of the dialog.
                alert.messageText = "A working folder was left by an interrupted job"
                // Body: what the folder is, a size warning, and how to see hidden folders in Finder. Keep is the safe default (first button).
                alert.informativeText = item.description + "\n\nIt may be large. Keep it if you are not sure; you can "
                    // Second half of the body text (string concatenation).
                    + "also look at it in the Finder (it is hidden: press Command-Shift-Period)."
                // First button is the default one: pressing Return keeps the folder.
                alert.addButton(withTitle: "Keep")
                // Second button; hasDestructiveAction draws it in the destructive style so it is not hit by habit.
                alert.addButton(withTitle: "Move to Trash").hasDestructiveAction = true
                // Show the dialog and wait; true only when the person clicked the second button.
                let moves = alert.runModal() == .alertSecondButtonReturn
                // Release the shared gate so other alerts may be shown.
                CompletionAlerts.gate.end("leftover")
                // Keep (or no worker script available) means do nothing more for this folder.
                guard moves, let script = engine else { continue }
                // Ask the worker to trash that exact path (--leftover-trash); only the person's click gets here.
                let said = await Self.quietWorker(script, ["--leftover-trash", item.path])
                // Record the worker's reply in the log so there is a trace of what was trashed.
                transcript.append(said)
            }
        }
    }

    /// Look, as the app starts, for folders it recorded as in progress. Those that held only copies are cleared.
    /// Called once at launch; the worker itself clears folders that held only copies, and reports the rest.
    func findLeftovers() {
        // No worker script found means nothing to scan with.
        guard let script = engine else { return }
        // Run the scan off the caller's turn; the work is awaited so the window never freezes.
        Task { @MainActor in
            // Run the worker with --leftovers and collect everything it printed.
            let said = await Self.quietWorker(script, ["--leftovers"])
            // Look at each output line.
            for line in said.split(separator: "\n") {
                // Lines with this tag carry the JSON list of folders to ask about; any other line is ordinary log text.
                if line.hasPrefix("MEEDYA_LEFTOVERS=") { noteLeftovers(String(line)) } else { transcript.append(line + "\n") }
            }
        }
    }

    /// Run the worker script once with the given arguments and return everything it printed (stdout and stderr together). Used for short side tasks (scan, trash) that need no progress display. Returns "" when the process cannot start.
    private nonisolated static func quietWorker(_ script: URL, _ arguments: [String]) async -> String {
        // Detached task at .utility priority so the blocking read below never runs on the main actor.
        await Task.detached(priority: .utility) {
            // Foundation Process launches an external program; Pipe carries its output back.
            let worker = Process(), pipe = Pipe()
            // The system Python 3 (see the macOS Python note in the docs); not the user's PATH, so behaviour is the same on every Mac.
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B stops Python writing .pyc cache files into the app bundle; then the script and its own arguments.
            worker.arguments = ["-B", script.path] + arguments
            // Run beside the script so its relative imports of sibling modules work.
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            // The app's environment with the FFmpeg choice (D-434).
            worker.environment = FFmpegChoiceSetting.workerBase()
            // Send normal output to the pipe.
            worker.standardOutput = pipe
            // Send error output to the same pipe so nothing is lost and order is kept.
            worker.standardError = pipe
            // No input: the worker must never wait for typing.
            worker.standardInput = FileHandle.nullDevice
            // run() throws if the program cannot start; try? turns that into nil and we return an empty string.
            guard (try? worker.run()) != nil else { return "" }
            // Read until the worker closes its output, i.e. until it ends.
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            // Reap the process so it does not linger as a zombie.
            worker.waitUntilExit()
            // Decode as UTF-8, replacing any invalid bytes instead of failing.
            return String(decoding: data, as: UTF8.self)
        // .value waits for the detached task and returns its string result.
        }.value
    }

    /// Stop the running remux or join and let the app quit when it has ended, with its working folders removed.
    /// Used when the person quits while work runs: stop first, then let the termination proceed.
    func stopThenQuit() {
        // Ask the running job to stop; its working folders are removed as part of stopping.
        stopRunningJob()
        // Wait without blocking the main thread.
        Task { @MainActor in
            // Poll every 0.2 s (200_000_000 ns) until the job has really ended.
            while running { try? await Task.sleep(nanoseconds: 200_000_000) }
            // Tell AppKit the delayed quit may now complete (answers applicationShouldTerminate that returned .terminateLater).
            NSApp.reply(toApplicationShouldTerminate: true)
        }
    }

    /// The listed files that can be queued now: inspected, not blocked under their effective options, and with no unusable trim.
    var runnable: [URL] {
        sources.filter { source in
            // Not inspected yet: not runnable.
            guard let inspection = inspections[source] else { return false }
            // nil blocker = can run; own sheet wins.
            return inspection.blocker(for: overrides[source] ?? options) == nil && trimBlocker(source) == nil
        }
    }

    // Heading shown above the progress bar; read-only outside this class.
    @Published private(set) var progressLabel = "Queue Progress"

    /// True when the single-file Remux Now action is allowed: idle, exactly one file listed, and that file is runnable.
    var canRemuxNow: Bool {
        // Every condition must hold, so Remux Now never starts while a queue run or inspection is in progress.
        !running && !inspecting && sources.count == 1 && runnable.count == 1
    }

    /// Return alternate ALAC donors only when the current options can use them.
    /// Groups are the alternative audio sources the person can pick from for the ALAC output.
    fileprivate func alacGroups(for source: URL) -> [ALACSourceGroup] {
        // The file's own options if it has any, else the batch options.
        let selected = overrides[source] ?? options
        // ALAC extras apply only when asked for, only to MP4-family outputs (MKV keeps tracks natively), and only for a file that can run at all.
        guard selected.addALAC, selected.format != "MKV",
              let inspection = inspections[source], inspection.blocker(for: selected) == nil else { return [] }
        // The groups found during inspection; ?? [] when inspection found none.
        return inspection.alacSourceGroups ?? []
    }

    /// Describe one file’s effective choices and compatibility limits before queueing.
    /// The section chosen for a file, or nil when Start and End are both blank (no trim, D-011).
    /// NOTE: the doc line above ("Describe one file's effective choices...") looks like it belongs to queueSummary, not here.
    fileprivate func trimRange(_ source: URL) -> ClipRange? {
        // No range entry for this file means no trim.
        guard let range = remuxRanges[source] else { return nil }
        // Local closure: true when the text is empty or only spaces.
        let blank = { (text: String) in text.trimmingCharacters(in: .whitespaces).isEmpty }
        // Both ends blank is treated as "no trim" so an emptied field cannot leave a stale trim behind.
        return blank(range.start) && blank(range.end) ? nil : range
    }

    /// Why a trim that is set cannot be used with the file's current choices, or nil when it can. A trim is never
    /// dropped quietly: a whole-file copy or a sound-only output has no section to cut, so the file is not queued
    /// until the trim is cleared or the format is changed.
    /// Returns the message to show, or nil when the trim is usable.
    fileprivate func trimBlocker(_ source: URL) -> String? {
        // No trim set, or no inspection facts yet, so nothing can be blocking.
        guard trimRange(source) != nil, let info = inspections[source] else { return nil }
        // The options this file will really use.
        let selected = overrides[source] ?? options
        // Audio outputs have no picture to cut a section from.
        if selected.isAudio {
            // The message tells the person both ways out.
            return "A trim needs a video format as the output. Choose MKV, MP4 or MOV, or clear the trim."
        }
        // Whole-file copy outputs (Apple spatial audio, timed data) are not re-muxed track by track, so no section can be taken.
        if info.copiesWhole(selected.format) {
            // The message names the format and both ways out.
            return "This file is copied whole to \(selected.format) (Apple spatial audio, 3D video with two views or timed data), which cannot be trimmed here. Clear the trim or choose another format."
        }
        // Trim is usable.
        return nil
    }

    /// What the row says about a trim: the section, and that the file is always a new one.
    /// Row text for the list. Frame numbers are used when the join unit setting is "frames".
    fileprivate func trimLine(_ source: URL) -> String? {
        // No trim, no line.
        guard let range = trimRange(source) else { return nil }
        // A trim that cannot be used is shown as a warning, never dropped quietly.
        if let why = trimBlocker(source) { return "Trim set but cannot be used: \(why)" }
        // The unit setting (frames or time) decides how the start and end are worded.
        let frames = joinUnit == "frames"
        // Blank start reads "the start" (or "frame 1"); a typed value gets "frame " in front when in frames mode.
        let start = range.start.isEmpty ? (frames ? "frame 1" : "the start") : (frames ? "frame " : "") + range.start
        // Blank end reads "the end" (or "the last frame").
        let end = range.end.isEmpty ? (frames ? "the last frame" : "the end") : (frames ? "frame " : "") + range.end
        // Final text; says a new file is always made and the sound is copied unchanged.
        return "Trim: \(start) to \(end) · a new file, sound copied exactly"
    }

    /// One-line description of what will happen to a file, shown in its list row: its blocker if it has one, else the format plus each choice that really applies, joined by " · ". Choices that do not apply to this file are left out (#388).
    func queueSummary(for source: URL) -> String {
        // No facts yet: say inspecting, or that inspection failed.
        guard let info = inspections[source] else {
            // Failed files are tracked separately so the message differs.
            return inspectionFailures.contains(source) ? "Inspection failed" : "Inspecting…"
        }
        // Stored choices for the file (own sheet or batch).
        let stored = overrides[source] ?? options
        // A blocked file shows only the reason it cannot run.
        if let blocker = info.blocker(for: stored) { return blocker }
        // An unusable trim is also shown as the reason.
        if let why = trimBlocker(source) { return why }
        // The summary says what will happen, so a choice that does not apply to this file is left out of it (#388).
        // Drop choices that do not apply to this file; audio and whole-file copies are shown as stored.
        let selected = stored.isAudio || info.copiesWhole(stored.format) ? stored
            // effective() switches off options (captions, HDR...) the file cannot use.
            : stored.effective(for: info, trimmed: trimRange(source) != nil)
        // Whole-file copy path (Apple spatial audio, 3D video with two views or timed data): tracks are copied as they are.
        if info.copiesWhole(selected.format) {
            // Start the list of phrases to join with middle dots.
            var choices = [selected.format, "Tracks copied as they are"]
            // leftOut lists track kinds this output cannot hold; say so when any exist.
            if let left = info.leftOut?[selected.format], !left.isEmpty {
                // Name what is dropped, so nothing is lost silently.
                choices.append("Leaves out " + left.joined(separator: ", "))
            }
            // Final phrases: other options are ignored here and the original is kept.
            return (choices + ["Other options do not apply", "Original kept"]).joined(separator: " · ")
        }
        // Audio-only output path.
        if selected.isAudio {
            // Audio is copied without re-encoding where the format allows.
            var choices = [selected.format, "Audio copied without re-encoding"]
            // Same left-out note for audio outputs.
            if let left = info.leftOut?[selected.format], !left.isEmpty {
                // Name what is dropped.
                choices.append("Leaves out " + left.joined(separator: ", "))
            }
            // Music lookup is shown only when asked for on this file and the MusicBrainz tick in Settings is on.
            if selected.musicLookup && CatalogChoices.musicBrainzOn(in: UserDefaults.standard) { choices.append("Music lookup") }
            // The separate IAMF copy, when ticked and possible (D-309).
            if selected.iamf, let plan = info.facts?.iamfPlan, plan.available { choices.append("IAMF copy: " + IAMFCopy.kindWords(plan.kind)) }
            // Audio exports never replace the source.
            choices.append("Original kept")
            // Join with middle dots.
            return choices.joined(separator: " · ")
        }
        // Video path: start with the output format.
        var choices = [selected.format]
        // Say when closed captions hidden inside the video stream were detected.
        if info.capabilities.contains("embedded-cea") { choices.append("Embedded CEA detected") }
        // Subtitles are listed only when asked for and the file has some.
        if selected.includeSubtitles && info.capabilities.contains("subtitle") {
            // Subtitles are carried across.
            choices.append("Keep subtitles")
            // `selected` already has the captions that do not apply switched off (OptionRules.effective, #388).
            // Name the caption kinds that will be extracted.
            if selected.cea608 { choices.append("CEA-608") }
            // Same for CEA-708.
            if selected.cea708 { choices.append("CEA-708") }
        }
        // Collect HDR labels of the video tracks, ignoring plain SDR.
        let hdrSummary = info.videoHdr.map(\.summary).filter { $0 != "SDR" }
        // Show them joined by slashes when any exist.
        if !hdrSummary.isEmpty { choices.append(hdrSummary.joined(separator: " / ")) }
        // MKV with caption extraction already carries those facts, so the HDR generation labels are skipped to avoid repeating them.
        if !(selected.format == "MKV" && selected.includeSubtitles && (selected.cea608 || selected.cea708)) {
            // Add the labels for HDR conversions chosen for this file.
            choices.append(contentsOf: selected.hdrLabels(for: info))
        }
        // AAC fallback is shown only when chosen and the file has audio.
        if selected.aac && info.capabilities.contains("audio") { choices.append("AAC if needed") }
        // Chosen sound re-encodes, one phrase each.
        let reencodes = selected.reencodes(for: info)
        choices.append(contentsOf: AudioReencode.rowPhrases(reencodes.tracks, reencodes.choices))
        // The separate IAMF copy, when ticked and possible (D-309). `selected` already has it switched off when it cannot be made.
        if selected.iamf, let plan = info.facts?.iamfPlan, plan.available { choices.append("IAMF copy: " + IAMFCopy.kindWords(plan.kind)) }
        // The IAMF sound inside the movie, when ticked and possible (D-309, #345).
        if selected.iamfInMovie, let plan = info.facts?.iamfPlan, plan.available { choices.append("IAMF sound inside: " + IAMFCopy.kindWords(plan.kind)) }
        // Lossless companion outputs (extra tracks made alongside) get one summary phrase when there are any.
        if let line = CompanionRows.rowLine(info.companionOutcomes(for: selected)) {
            // Add that phrase.
            choices.append(line)
        } else {
            // Otherwise list each lossless codec that may be produced.
            for codec in selected.losslessCodecs(for: info.capabilities) {
                // For example "FLAC if needed".
                choices.append(codec.uppercased() + " if needed")
            }
        }
        // The Stereoscopic choice is shown only when it is not Auto and the worker allows it for this format.
        if let phrase = StereoChoice.rowPhrase(StereoChoice.resolve(choice: selected.stereoscopic, info: info.stereo?.value,
                                                                    format: selected.format, fileName: "").send) {
            // Say it.
            choices.append(phrase)
        }
        // A job that replaces the original makes no new copy, so the three picture changes below are not made (D-465 to D-467).
        let replacesOriginal = trimRange(source) == nil && !selected.reencodesSound(for: info) && selected.overwrite && info.container == selected.format
        // What the row says in that case.
        let onlyOnCopy = "not added: this job replaces the original, and these changes are only made on a new copy"
        // The whole-film crop (D-465): shown only while the Setting is on, for the containers that can hold it.
        if ["MKV", "MP4", "MOV"].contains(selected.format), let hide = info.hideBars?.value {
            if replacesOriginal { choices.append("Bars " + onlyOnCopy) } else {
            // Either what will happen, or why not, in plain words.
            choices.append(hide.ok ? "Bars hidden (whole film)" : "Bars not hidden: " + (hide.reason ?? "not possible for this file"))
            }
        }
        // Dolby Vision Level 5 (D-466): shown only while the Setting is on. A profile 7 video says what to choose, because the 8.1 change is chosen per file.
        if ["MKV", "MP4", "MOV"].contains(selected.format), let level5 = info.dvLevel5?.value {
            if replacesOriginal { choices.append("DV Level 5 " + onlyOnCopy) } else {
            // Either what will happen, or why not, in plain words.
            choices.append(level5.ok ? "DV Level 5 (track \(level5.track ?? 1))" : "DV Level 5 not added: " + (level5.reason ?? "not possible for this file"))
            }
        }
        // Picture-shape flags (D-467): shown only while the Setting is on.
        if ["MKV", "MP4", "MOV"].contains(selected.format), let flags = info.afd?.value {
            if replacesOriginal { choices.append("AFD flags " + onlyOnCopy) } else {
            // Either what will happen, or why not, in plain words.
            choices.append(flags.ok ? "AFD flags (track \(flags.track ?? 1))" : "AFD flags not added: " + (flags.reason ?? "not possible for this file"))
            }
        }
        // A trim always makes a new file.
        if trimRange(source) != nil {
            // Say so.
            choices.append("Trimmed: new file only")
        } else if selected.reencodesSound(for: info) {
            choices.append("New file only; original kept")
        // Overwrite is only meaningful when the output format equals the source container; the old file goes to the Trash, never deleted.
        } else if selected.overwrite && info.container == selected.format {
            // Say the original is replaced via Trash.
            choices.append("Replace original via Trash")
        // Separate option: move the source to the Trash after a successful export.
        } else if selected.trashSourceAfterExport {
            // Say so.
            choices.append("Trash source after export")
        }
        // Packaging adds tags and sidecar files.
        if selected.package {
            // Say so.
            choices.append("Tags and sidecars")
            // Catalog lookup is a package extra.
            if selected.lookup { choices.append("Catalog lookup") }
            // Trickplay (scrub preview images) is a package extra, made only where supported.
            if selected.trickplay { choices.append("Trickplay if supported") }
        }
        // Final text.
        return choices.joined(separator: " · ")
    }

    /// Identify an inapplicable per-file HDR generation choice.
    /// Returns a note when Dolby Vision generation was requested but will be skipped for this file, else nil.
    func hdrApplicability(for source: URL) -> String? {
        // No facts yet means no note.
        guard let inspection = inspections[source] else { return nil }
        // Ask the options using the file's effective choices.
        return (overrides[source] ?? options).skippedDolbyVisionNote(for: inspection)
    }

    /// Open a native picker and remember the last directory containing an accepted file.
    /// Returns the chosen files that pass the supported-type filter (empty when cancelled).
    private func selectMedia(multiple: Bool, types: [String] = MediaTypes.fileTabs) -> [URL] {
        // NSOpenPanel is the standard file-chooser.
        let picker = NSOpenPanel()
        // Title names the formats allowed for the calling tab.
        picker.title = types == MediaTypes.video ? "Choose MKV, MP4, M4V or MOV files"
            : types == MediaTypes.fileTabs ? "Choose MKV, MP4, M4V, MOV or television recording files"
            : types == MediaTypes.joinTypes ? "Choose MKV, MP4, M4V, MOV, television recording or DVD and camcorder (VOB, MPG, MOD, TOD) files"
            : "Choose video or audio files"
        // Files only; folders cannot be chosen.
        picker.canChooseDirectories = false
        // Multiple files only where the caller asked for it.
        picker.allowsMultipleSelection = multiple
        // Settings store used to remember the last folder.
        let defaults = UserDefaults.standard
        // Key under which that folder path is kept.
        let key = "lastMediaDirectory"
        // Open the panel in the last used folder, but only if it still exists and is a directory.
        if let path = defaults.string(forKey: key),
           (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            // Start the panel there.
            picker.directoryURL = URL(fileURLWithPath: path, isDirectory: true)
        }
        // Show the panel and wait; Cancel returns an empty list.
        guard picker.runModal() == .OK else { return [] }
        // Keep only files of the allowed types (the panel can return others if the person typed a path).
        let files = picker.urls.filter { isSupportedMedia($0, types) }
        // Remember where the last accepted file lives for next time.
        if let last = files.last {
            // Store its folder path.
            defaults.set(last.deletingLastPathComponent().path, forKey: key)
        }
        // Return the accepted files in the order chosen.
        return files
    }

    /// Stage picker selections for inspection before allowing them into the queue.
    /// Entry point for the Add Files button and menu.
    func addFiles() {
        // Ignore while a drop is still being read, so the same files cannot be added twice.
        guard !loadingDrop else { return }
        // Pick files of all supported kinds and hand them to enqueue, which inspects them before they join the list.
        enqueue(selectMedia(multiple: true, types: MediaTypes.all))
    }

    /// Load Finder item providers in order and route the results to the active workflow.
    /// Returns true when the drop is accepted. Providers may finish loading out of order, so results are stored by index and applied in order.
    func dropFiles(_ providers: [NSItemProvider]) -> Bool {
        // Capture the tab now; the person may switch tabs before the async loading ends.
        let target = tab
        // One drop at a time.
        guard !loadingDrop else { return false }
        // Refuse when the target tab is busy: Properties reads one file, Joining must not be mid-join, other tabs must not be inspecting.
        guard target == .properties || (target == .joining ? !joinTabLocked : !inspecting) else { return false }
        // Properties tab takes exactly one file.
        if target == .properties {
            // Already reading a file.
            guard !readingProperties else { return false }
            // More than one dropped item is refused with an explanation.
            guard providers.count == 1 else {
                // Message shown on the tab.
                propertiesStatus = "Drop one file at a time."
                // Reject the drop.
                return false
            }
        }
        // Metadata tab also takes exactly one file, and not while editing or running.
        if target == .metadata {
            // Editing a file's tags while a job runs could conflict; beside a queue, only a file no job uses (D-326).
            guard !metadataLocked, !joining, !metadataDraft.editing else { return false }
            // Same single-file rule.
            guard providers.count == 1 else {
                // Message on the Metadata tab.
                metadataStatus = "Drop one media file at a time."
                // Reject.
                return false
            }
        }
        // Keep only providers that offer a file URL (not text or images).
        let fileProviders = providers.filter { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }
        // Nothing usable dropped.
        guard !fileProviders.isEmpty else { return false }
        // Block new drops until these are read.
        loadingDrop = true
        // DispatchGroup lets us wait for all the asynchronous loads to finish.
        let group = DispatchGroup()
        // Loaded URLs keyed by drop position so order can be restored.
        var files: [Int: URL] = [:]
        // Visit each provider with its position.
        for (index, provider) in fileProviders.enumerated() {
            // Count one load as outstanding.
            group.enter()
            // Ask for the file URL; the callback may run on any thread and the item may arrive as a URL or as URL bytes.
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                // Accept either a URL object or its data form (Finder sends both styles).
                let url = (item as? URL)
                    // Data case: rebuild the URL from its bytes.
                    ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                // Touch shared state only on the main thread.
                DispatchQueue.main.async {
                    // Store at its original position.
                    if let url { files[index] = url }
                    // Mark this load done.
                    group.leave()
                }
            }
        }
        // Apply the loaded URLs in their received order even if the providers finish out of order.
        // Runs on the main thread once every load has finished.
        group.notify(queue: .main) {
            // Allow new drops again.
            self.loadingDrop = false
            // On every exit path, show any file that was waiting to be shown.
            defer { self.showPendingFileSoon() }
            // Sort the positions and read the URLs back in drop order.
            let dropped = files.keys.sorted().compactMap { files[$0] }
            // One disc image or disc folder opens the Save from a Disc sheet; such a drop did nothing before.
            // The Properties tab still reads a dropped file's report, so a disc dropped there is not taken.
            if target != .properties, dropped.count == 1, DiscRules.classify(url: dropped[0]) != nil { self.openDisc(dropped[0]); return }
            // Route to the tab that was in view when the drop happened.
            if target == .properties {
                // No URL arrived.
                guard let source = dropped.first else {
                    // Tell the person.
                    self.propertiesStatus = "Could not read the dropped file."
                    return
                }
                // Forget any file queued earlier so this one wins.
                self.pendingProperties = nil
                // Read its properties.
                self.inspectProperties(source)
            // Metadata tab route.
            } else if target == .metadata {
                // State may have changed while loading; check again.
                guard !self.metadataLocked, !self.inspecting, !self.joining, !self.metadataDraft.editing else { return }
                // One supported media file is needed.
                guard let source = dropped.first, self.isSupportedMedia(source) else {
                    // Explain what is accepted.
                    self.metadataStatus = "Drop a single MKV, MP4, M4V, MOV or television recording (TS, M2TS, MTS) file."
                    return
                }
                // Load the file's tags for editing.
                self.setMetadataSource(source)
            // Joining tab route.
            } else if target == .joining {
                // A join already running cannot take more clips.
                guard !self.joinTabLocked else { return }
                // Add the clips in dropped order.
                self.appendJoinClips(dropped)
            } else {
                // Remux tab: add and inspect the files; fromDrop true marks how they arrived.
                self.enqueue(dropped, fromDrop: true)
            }
        }
        // Accepted; the work completes asynchronously.
        return true
    }

    /// Add files opened from Finder or dropped on the Dock icon to the tab in view.
    /// Called by the app delegate for Finder Open With, Dock drops and command-line opens.
    fileprivate func openFiles(_ urls: [URL]) {
        // One disc image or disc folder opens the Save from a Disc sheet.
        if urls.count == 1, DiscRules.classify(url: urls[0]) != nil { openDisc(urls[0]); return }
        // Keep only supported media of any kind.
        let files = urls.filter { isSupportedMedia($0, MediaTypes.all) }
        // Nothing usable.
        guard !files.isEmpty else { return }
        // True when every file is video (the Metadata tab handles video only).
        let allVideo = files.allSatisfy { isSupportedMedia($0) }
        // Joining tab in view and idle: add as clips, but only if every file is a joinable type.
        if tab == .joining && !joinTabLocked && files.allSatisfy({ isSupportedMedia($0, MediaTypes.joinTypes) }) {
            // Add as clips.
            appendJoinClips(files)
        // Properties tab shows one file.
        } else if tab == .properties && files.count == 1 {
            // Show it.
            showProperties(of: files[0])
        // Metadata tab edits one video file, if not already editing.
        } else if tab == .metadata && files.count == 1 && allVideo && !metadataDraft.editing {
            // Open it for editing.
            showMetadata(of: files[0])
        } else {
            // Anything else goes to the Remux tab, switching to it.
            tab = .remuxing
            // Park the files first, because inspecting may already be running.
            openedWhileBusy.append(contentsOf: files)
            // Add them now if idle; otherwise they wait.
            addOpenedFiles()
        }
    }

    /// Adds files that arrived while the app was busy, once it is idle.
    private func addOpenedFiles() {
        // Wait while an inspection runs, and stop when nothing is parked.
        guard !inspecting, !openedWhileBusy.isEmpty else { return }
        // Take the parked files.
        let files = openedWhileBusy
        // Empty the parking list so they are not added twice.
        openedWhileBusy = []
        // Add and inspect them.
        enqueue(files, fromDrop: true)
    }

    /// Command-O chooses files for whichever tab is in view.
    /// Backs the File > Open menu item.
    fileprivate func openForCurrentTab() {
        // Each tab has its own way of choosing a file.
        switch tab {
        // Remux and Queue tabs: add files, unless an inspection runs.
        case .remuxing, .queue: if !inspecting { addFiles() }
        // Joining tab: choose clips.
        case .joining: addJoinClips()
        // Properties tab: choose the one file to read.
        case .properties: choosePropertiesSource()
        // Metadata tab: choose a file unless one is being edited.
        case .metadata: if !metadataDraft.editing { chooseMetadataSource() }
        }
    }

    /// Reorder join clips by dragging.
    /// Reorder the clips of a join after a drag in the list.
    /// - Parameter offsets: positions of the dragged rows. - Parameter destination: the row they are dropped before (SwiftUI onMove semantics).
    func moveJoinClips(from offsets: IndexSet, to destination: Int) {
        // The order is fixed once a join runs; moving rows then would not change what is joined.
        guard !joinTabLocked else { return }
        // Array.move(fromOffsets:toOffset:) is the standard SwiftUI helper for onMove; it handles the index shift when moving downward.
        joinList.move(fromOffsets: offsets, toOffset: destination)
    }

    /// Files that Properties can switch between.
    /// Order: Properties history first, then Remux sources, then join sources; the list is the picker's choices.
    fileprivate var knownFiles: [URL] {
        // Tracks files already included, compared by standardized URL so ./a and a count as one.
        var seen = Set<URL>()
        // Set.insert returns (inserted: Bool, ...); using .inserted as the filter condition keeps only the first occurrence of each file.
        return (propertiesHistory + sources + joinSources).filter { seen.insert($0.standardizedFileURL).inserted }
    }

    /// The model with the whole-file measurements put in; changed whenever either one changes.
    /// Combines the quick tool report (propertiesBase) with the whole-file measurements (scanDocuments); the result is nil while there is no base report.
    fileprivate func refreshPropertiesModel() {
        // Optional chaining: nil base stays nil; applying(scan:) returns a new model value with the measurements merged in.
        propertiesModel = propertiesBase?.applying(scan: scanDocuments)
    }

    /// True once there is a report to copy, save or search.
    /// Drives whether the Copy, Save and Search controls are enabled.
    var hasPropertiesReport: Bool { propertiesModel != nil }

    /// What Copy Report and the raw views work on: the grouped report, or the tool's own report on screen.
    /// Returns "" when there is no report. The text depends on the view mode the person chose.
    var propertiesText: String {
        // No report yet.
        guard let model = propertiesModel else { return "" }
        // One case per view mode; the compiler checks every mode is handled.
        switch propertiesMode {
        // Grouped report, filtered by level, search words and which groups are shown.
        case .grouped:
            // appVersion and date go in the report footer so a saved report says which build made it.
            return model.reportText(level: propertiesLevel, search: propertiesSearch, show: propertiesShow, appVersion: appVersionDetail,
                                    // Today's date, formatted by the exporter.
                                    date: PropertiesExport.dateText(Date()))
        // MediaInfo's own text; the longer "everything" form is used only at that level and when it exists.
        case .mediaInfo: return propertiesLevel == .everything && !model.mediaInfoFullText.isEmpty ? model.mediaInfoFullText : model.mediaInfoText
        // ffprobe's JSON as returned.
        case .ffprobe: return model.ffprobeText
        // The whole-file analysis sections, separated by blank lines.
        case .measurements: return analysisSections.joined(separator: "\n\n")
        }
    }

    /// Save the report on screen: grouped text or JSON, or the raw text of the tool being shown.
    /// Writes via PropertiesExport, which shows its own save panel; any error message is put in propertiesStatus. Nothing is saved when no report exists.
    func saveReport() {
        // Needs a file and its report.
        guard let source = propertiesSource, let model = propertiesModel else { return }
        // nil means success; otherwise holds the message to show.
        var failure: String?
        // Base name for the saved file.
        let name = source.deletingPathExtension().lastPathComponent
        // Grouped view saves the structured report; raw views save the tool's own text.
        if propertiesMode == .grouped {
            // Copy so adding the scan text does not change the model on screen.
            var whole = model
            // Put the measurement sections into the raw data so JSON output includes them.
            whole.raw["scanText"] = .array(analysisSections.map { .string($0) })
            // save returns an error text or nil; unfinished warns inside the report when analysis is still running.
            failure = PropertiesExport.save(model: whole, level: propertiesLevel, search: propertiesSearch, show: propertiesShow,
                                            appVersion: appVersionDetail, name: name, directory: source.deletingLastPathComponent(),
                                            // true while whole-file analysis is still running.
                                            unfinished: analysing)
        } else {
            // ffprobe output is JSON, so it is saved as .json; the rest as .txt.
            let json = propertiesMode == .ffprobe
            // A note is appended when the analysis had not finished, so a partial report cannot be mistaken for a full one.
            failure = PropertiesExport.saveRaw(propertiesText + (analysing ? "\n\nThe whole-file analysis was still running when this report was saved." : ""),
                                               // File name carries the view name (for example "clip mediainfo").
                                               name: name + " " + propertiesMode.rawValue.lowercased(), suffix: json ? "json" : "txt",
                                               // Save next to the source file by default.
                                               directory: source.deletingLastPathComponent())
        }
        // Show the failure message on the Properties tab.
        if let failure { propertiesStatus = failure }
    }

    /// Accept a regular file of one of these types. Remuxing takes video and audio; other tabs take video.
    /// - Parameters: url the item; types allowed lowercase extensions (default: all tab types). Returns true for a file URL (not a web address) whose extension is allowed and that is not a folder named like a file.
    private func isSupportedMedia(_ url: URL, _ types: [String] = MediaTypes.fileTabs) -> Bool {
        // Extension check is lowercase on both sides; a folder named "x.mkv" is rejected by the isDirectory test.
        url.isFileURL && types.contains(url.pathExtension.lowercased()) &&
            // != true means a failed read counts as "not a directory" so unreadable items are judged by extension alone.
            (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) != true
    }

    /// Deduplicate source selections and apply saved defaults only when starting an empty batch.
    /// - Parameters: files the dropped or chosen URLs; fromDrop true when they came from a drop or Open With. Defaults (renaming, subtitles, trash) are re-read from Settings only when the batch is empty, so a batch in progress keeps the person's sheet choices.
    private func enqueue(_ files: [URL], fromDrop: Bool = false) {
        // One inspection round at a time; new files wait (open-while-busy handles that case).
        guard !inspecting else { return }
        // Drop anything that is not media of a known type.
        let supported = files.filter { isSupportedMedia($0, MediaTypes.all) }
        // A single file is also offered to the Properties and Metadata tabs.
        if supported.count == 1 { offerToFileTabs(supported[0]) }
        // Already listed files, standardized so the same file is never added twice.
        var queued = Set(sources.map { $0.standardizedFileURL })
        // Set.insert's .inserted is true only the first time, so duplicates within the drop are also removed.
        let added = supported.filter { queued.insert($0.standardizedFileURL).inserted }
        // Remember the dropped folder for the next Add Files panel.
        if fromDrop, let last = added.last {
            // Store the folder path under the shared key.
            UserDefaults.standard.set(last.deletingLastPathComponent().path, forKey: "lastMediaDirectory")
        }
        // Tell the person nothing usable was dropped (not while running, where status shows progress).
        if fromDrop && supported.isEmpty && !running {
            // The message shown.
            status = "Drop video or audio files to add them."
        }
        // Nothing new: stop.
        guard !added.isEmpty else { return }
        // Starting a fresh batch: reset options from Settings.
        if sources.isEmpty && pendingJobs.isEmpty && activeJob == nil {
            // An audio format chosen for an earlier batch does not carry over to new files.
            // An audio format chosen earlier is not carried to new files.
            if options.isAudio { options.format = QueueOptions().format }
            // Track-title renaming flags come from Settings defaults.
            options.renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
            // Same for audio.
            options.renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
            // Same for subtitles.
            options.renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
            // Whether subtitles are kept by default.
            options.includeSubtitles = SubtitleDefaults.keepsSubtitles
            // Which closed-caption standards (608, 709...) Settings extracts by default.
            let captionFormats = SubtitleDefaults.captionFormats
            // CEA-608 on when listed in Settings.
            options.cea608 = captionFormats.contains(608)
            // CEA-708 on when listed in Settings.
            options.cea708 = captionFormats.contains(708)
            // Trash-the-source default from Settings.
            options.trashSourceAfterExport = UserDefaults.standard.bool(forKey: RemuxSettings.trashSourceKey)
        }
        // List the new files now so rows appear while inspecting.
        sources.append(contentsOf: added)
        // Start inspecting just the new files.
        inspect(added)
    }

    /// Retry the sources whose initial inspection failed.
    /// Used by the Retry button; inspectionFailures is cleared inside inspect for the files retried.
    func retryInspection() {
        // Pass the failed list; inspect removes them from the failures first, then adds back any that fail again.
        inspect(inspectionFailures)
    }

    /// Probe source files off the main actor and retain diagnostics for unrecognized files.
    /// Runs the worker once per file (`--queue-inspect`) on a background thread, decodes its JSON (track facts and option facts), and stores results or failure diagnostics. Sets `inspecting` while it works; never throws.
    private func inspect(_ files: [URL]) {
        // No worker script in the app bundle: record the failure for every file instead of crashing.
        guard let script = engine else {
            // Only add files not already listed as failed.
            inspectionFailures.append(contentsOf: files.filter { !inspectionFailures.contains($0) })
            // Message for the person.
            status = "The app bundle is missing its remux engine."
            // Put a formatted diagnostic in the log.
            transcript.append(WorkerDiagnostics.record("Inspecting files", reason: status) + "\n")
            return
        }
        // Disables Add Files and similar while the work runs.
        inspecting = true
        // Files being retried are no longer failed until proven otherwise.
        inspectionFailures.removeAll { files.contains($0) }
        // Start asynchronous work on the main actor; awaits below do not block the interface.
        Task {
            // Check that the helper tools (ffmpeg and others) exist; skipped when a job runs, because tools were checked to start it.
            if !running, !(await checkTools(script)) {
                // If setup did not finish, all these files count as failed so Retry is offered.
                inspectionFailures.append(contentsOf: files)
                // Release the flag.
                inspecting = false
                // Tell the person what to do.
                status = "Tool setup did not complete. Retry inspection when ready."
                return
            }
            // The person's picture settings reach this worker too, so the cover size it predicts follows a lowered setting.
            // Picture settings (cover size) travel to the worker as environment variables.
            let pictureEnvironment = PictureSettings.environment
            // The IAMF choices from Settings, read once on the main thread.
            let iamfEnvironment = AudioSettings.iamfEnvironment
            // Run the whole loop on a background thread; returns the found facts and the failures together.
            let model = self
            let (results, failures) = await Task.detached {
                // Successful results by source file.
                var found: [URL: QueueInspection] = [:]
                // Failed files with the text to show.
                var failures: [(URL, String)] = []
                // One worker process per file, one after another, so the load stays low.
                for (number, url) in files.enumerated() {
                    // Say which file is being read, so a long read does not look frozen. An MKV may get the second-eye check,
                    // which can take up to 5 minutes for a cloud or network file (#486 item 5, D-298).
                    let note = SecondEyeNotice.queueStatus(name: url.lastPathComponent, number: number + 1, of: files.count)
                    await MainActor.run { if !model.running { model.status = note } }
                    // The worker is a Python script run by the system Python 3.
                    let worker = Process()
                    // Output channel: both stdout and stderr go here.
                    let pipe = Pipe()
                    // System Python 3 location.
                    worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                    // -B no .pyc files; -X faulthandler prints a traceback if Python itself crashes, which helps diagnose failures.
                    worker.arguments = ["-B", "-X", "faulthandler", script.path, "--queue-inspect", url.path]
                    // Start from the app's environment so PATH and HOME are inherited.
                    var environment = FFmpegChoiceSetting.workerBase()
                    // Lets the worker include the app version in tags and logs.
                    environment["MEEDYA_APP_VERSION"] = appVersionDetail
                    // Merge picture settings; the closure keeps the new value if a key exists in both.
                    environment.merge(pictureEnvironment) { _, new in new }
                    // The second-eye check switch (D-298).
                    environment.merge(RemoteSecondViewSetting.environment) { _, new in new }
                    // The IAMF choices, so the plan shown matches what a job would make (D-309).
                    environment.merge(iamfEnvironment) { _, new in new }
                    // Use the combined environment.
                    worker.environment = environment
                    // Collect output.
                    worker.standardOutput = pipe
                    // Collect errors in the same pipe.
                    worker.standardError = pipe
                    // do-catch handles a launch failure (for example the program cannot be started).
                    do {
                        // Start the process.
                        try worker.run()
                        // Close our copy of the write end so reading sees end-of-file when the worker exits; without this the read below would never finish.
                        try? pipe.fileHandleForWriting.close()
                        // Read all output to the end.
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        // Wait for the exit status.
                        worker.waitUntilExit()
                        // Success needs exit 0, parsable JSON and at least one capability (a file with nothing usable counts as failed).
                        if worker.terminationStatus == 0,
                           // Decode the track facts.
                           var result = try? JSONDecoder().decode(QueueInspection.self, from: data), !result.capabilities.isEmpty {
                            // The same JSON read again for the option rules (#388); a failure leaves `facts` nil.
                            // Decode the same JSON a second time as OptionFacts; failure leaves facts nil and the rules treat the file as unknown (#388).
                            result.facts = try? JSONDecoder().decode(OptionFacts.self, from: data)
                            // The IAMF settings this plan was made under (#502).
                            result.iamfSettings = iamfEnvironment
                            // Keep it.
                            found[url] = result
                        } else {
                            // Failure branch: the worker's text output.
                            let detail = String(decoding: data, as: UTF8.self)
                                // Remove leading and trailing blanks and newlines.
                                .trimmingCharacters(in: .whitespacesAndNewlines)
                            // Say whether the worker ran but returned nothing useful, or died (signal or code).
                            let reason = worker.terminationStatus == 0
                                // Message when exit status was 0.
                                ? "The worker returned no usable track information."
                                // Describe the exit code or signal.
                                : WorkerDiagnostics.termination(worker)
                            // Format a log entry with title, reason and output.
                            let diagnostic = WorkerDiagnostics.record("Inspecting \(url.lastPathComponent)",
                                                                      // the worker's output is stored with the record.
                                                                      reason: reason, output: detail)
                            // Remember the failure; if the worker said nothing, show only the diagnostic.
                            failures.append((url, detail.isEmpty ? diagnostic : "\(diagnostic)\n\(detail)"))
                        }
                    // The launch itself threw.
                    } catch {
                        // Record the launch problem.
                        let diagnostic = WorkerDiagnostics.record("Launching inspection for \(url.lastPathComponent)",
                                                                  // converts the thrown error to text.
                                                                  reason: WorkerDiagnostics.reason(error))
                        // Remember it.
                        failures.append((url, diagnostic))
                    }
                }
                // Result of the background closure.
                return (found, failures)
            // Wait for the detached task.
            }.value
            // Add new results, replacing older ones for the same file.
            inspections.merge(results) { _, latest in latest }
            // Look for Auro-3D immersive audio, only in sources that still are listed and have lossless sound.
            detectAuro(files.filter { hasLosslessAudio($0) && sources.contains($0) })
            // Move files the current format cannot hold to a usable one.
            chooseUsableFormats(for: files)
            // Record each failure on the main actor.
            for (url, detail) in failures {
                // Mark the file failed so its row shows "Inspection failed".
                inspectionFailures.append(url)
                // Put the details in the log.
                transcript.append("Could not inspect \(url.lastPathComponent):\n\(detail)\n")
            }
            // Inspection finished.
            inspecting = false
            // Do not overwrite the status of a running job.
            if !running {
                // Summary line for the person.
                status = inspectionFailures.isEmpty ? "Ready to add to queue." : "Could not inspect \(inspectionFailures.count) \(inspectionFailures.count == 1 ? "file" : "files")."
            }
        }
    }

    /// Clear staged inputs and overrides while keeping jobs already queued.
    /// Does not touch pendingJobs or the running job. Resets per-file options and edited chapters of the cleared files.
    func clear() {
        // Remember which files go so related checks can be released.
        let removed = Set(sources)
        // Empty the file list.
        sources.removeAll()
        // Cancel Auro-3D checks that were running for these files.
        releaseAuroChecks(removed)
        // Forget facts.
        inspections.removeAll()
        // Forget per-file sheets.
        overrides.removeAll()
        // Forget per-file ALAC choices.
        alacOverrides.removeAll()
        // Forget typed output names and trims, as removing a single file does (they used to survive Clear and came back with the file).
        customNames.removeAll()
        // Trim ranges.
        remuxRanges.removeAll()
        // Forget chapter edits; their picture folders go unless a queued job uses them.
        let forgotten = Array(editedChapters.values)
        editedChapters.removeAll()
        // Forget the per-file picture choices too.
        chapterPictureChoice.removeAll()
        for old in forgotten { releaseChapterFolder(of: old) }
        // Forget failures.
        inspectionFailures.removeAll()
        // Do not overwrite a running job's status.
        if !running {
            // Say what to do next.
            status = pendingJobs.isEmpty ? "Add video or audio files to begin." : "Queue ready."
        }
    }

    /// Remove one staged file without discarding options for other files.
    /// Refused while an inspection runs, because results arriving for a removed file would confuse the list. Updates the status line to match what is left.
    func removeSource(_ source: URL) {
        // Wait for inspection to finish.
        guard !inspecting else { return }
        // Do the removal.
        removeSources([source], discarding: true)
        // Status only when idle.
        if !running {
            // List empty.
            if sources.isEmpty {
                // Next-step message.
                status = pendingJobs.isEmpty ? "Add video or audio files to begin." : "Queue ready."
            // Some left, none failed.
            } else if inspectionFailures.isEmpty {
                // Message.
                status = "Ready to add to queue."
            } else {
                // Some left, some failed.
                status = "Could not inspect \(inspectionFailures.count) \(inspectionFailures.count == 1 ? "file" : "files")."
            }
        }
    }

    /// Only a file with lossless sound can hold Auro-3D.
    /// A "companion-..." capability means the file has lossless audio that companion outputs are made from; used to decide which files to check for Auro-3D.
    private func hasLosslessAudio(_ source: URL) -> Bool {
        // Optional chaining; ?? false when there are no facts yet.
        inspections[source]?.capabilities.contains { $0.hasPrefix("companion-") } ?? false
    }

    /// Discard staging and inspection data belonging to removed inputs.
    /// Shared by single removal and queueing; each dictionary is keyed by source URL.
    /// `discarding` is true only when the person throws the file away (the x button): then its edited chapters, picture choice and picture folder are forgotten too.
    /// Queueing passes false, because the new job owns the chapters and their picture folder until it finishes.
    private func removeSources(_ removed: Set<URL>, discarding: Bool = false) {
        // removeAll(where:) with a closure.
        sources.removeAll { removed.contains($0) }
        // Withdraw them from other tabs' hand-offs (pending Properties and Metadata).
        withdraw(removed)
        // Forget their failures.
        inspectionFailures.removeAll { removed.contains($0) }
        // Drop per-file state for each removed file.
        for source in removed {
            // Facts.
            inspections.removeValue(forKey: source)
            // Own sheet.
            overrides.removeValue(forKey: source)
            // ALAC choice.
            alacOverrides.removeValue(forKey: source)
            // Typed output name.
            customNames.removeValue(forKey: source)
            // Trim range.
            remuxRanges.removeValue(forKey: source)
            // Only when discarding: edited chapters and the picture choice are forgotten as Clear Input Files forgets them.
            if discarding {
                // The edit being forgotten.
                let forgotten = editedChapters.removeValue(forKey: source)
                // The per-file picture choice.
                chapterPictureChoice.removeValue(forKey: source)
                // Release the picture folder of the forgotten edit (unless a queued job uses it).
                releaseChapterFolder(of: forgotten)
            }
        }
        // Stop Auro-3D checks.
        releaseAuroChecks(removed)
    }

    // MARK: Claims on files, shared with other copies (D-326)

    /// The files a job reads and the name it writes.
    private func claimWants(_ job: QueuedRemux) -> [FileClaims.Want] {
        let what: String
        switch job.jobKind {
        case .remux: what = "a remux"
        case .join: what = "a join"
        case .metadataSave: what = "a metadata save"
        case .iamfCopy: what = "an IAMF copy"
        case .lookupTag: what = "a look-up and tag"
        // The engine's own word for a disc save (D-469).
        case .discSave: what = "a disc save"
        }
        var wants = job.inputs.map { FileClaims.Want(path: FileFacts.resolved($0.path), role: .source, what: what) }
        if !job.outputName.isEmpty {
            wants.append(.init(path: job.folder.appendingPathComponent(job.outputName).path, role: .output, what: what))
        }
        return wants
    }

    /// Holds exactly the claims the waiting and running jobs and the open editors need.
    fileprivate func syncClaims() {
        var wants = ((activeJob.map { [$0] } ?? []) + pendingJobs).flatMap { claimWants($0) }
        if let target = chapterTarget {
            wants.append(.init(path: target.source.path, role: .editor, what: "the chapter editor"))
        }
        if metadataDraft.editing || metadataDraft.hasEdits, let source = metadataSource {
            wants.append(.init(path: source.path, role: .editor, what: "the metadata editor"))
        }
        ThisCopy.claims.hold(wants)
    }

    /// The same, after the change in hand has finished, so a job moving from waiting to running is never let go between.
    private func scheduleClaimSync() {
        DispatchQueue.main.async { MainActor.assumeIsolated { self.syncClaims() } }
    }

    /// Why another copy's work stops this one from using these files, or nil.
    private func claimRefusal(_ wants: [FileClaims.Want]) -> String? {
        ThisCopy.claims.refusals(wants).first
    }

    /// `OutputNamer.taken`, also counting names another copy is writing or reading.
    private func takenNames(in folder: URL, reserved: Set<String>, listing: Bool) -> (String) -> Bool {
        let onDisk = OutputNamer.taken(in: folder, reserved: reserved, listing: listing)
        let claims = ThisCopy.claims
        return { name in onDisk(name) || claims.heldByOther(folder.appendingPathComponent(name).path) != nil }
    }

    /// The Edit button of the Metadata tab: the file is claimed while it is being edited.
    fileprivate func beginMetadataEditing() {
        if let source = metadataSource,
           let words = claimRefusal([.init(path: source.path, role: .editor, what: "the metadata editor")]) {
            metadataStatus = words
            return
        }
        metadataDraft.editing = true
        syncClaims()
    }

    /// Remove a waiting job and release the reserved destination path.
    /// - Parameter id: the job's identifier. While a queue runs, a waiting job may still be removed (D-315); the running
    ///   job is not in the waiting list, so it cannot be removed here.
    func removePendingJob(_ id: UUID) {
        // Nothing that needs the worker to be idle may be changed under it.
        guard canChangeWaitingJobs else { return }
        // Find the job; ignore if gone.
        guard let index = pendingJobs.firstIndex(where: { $0.id == id }) else { return }
        // remove(at:) returns the job; its destination key is freed so another job may use that output name.
        reservedDestinations.remove(pendingJobs.remove(at: index).destinationKey)
        // A queue is running: the bar and the "n of m" line count the jobs that are left.
        if queueRunning { updateQueueProgress() }
        // Nothing left to do: reset the hint (never over the running job's own line).
        else if pendingJobs.isEmpty && sources.isEmpty { status = "Add video or audio files to begin." }
    }

    /// A queue (or a single job started from a tab) is running. Waiting jobs may then be added, moved and removed, because
    /// the loop takes the next one live. Everything else that needs the worker to be idle stays locked.
    fileprivate var queueRunning: Bool { running && queueProgress != nil }

    /// The waiting jobs may be removed and moved: nothing runs, or a queue does (D-315 point 7).
    fileprivate var canChangeWaitingJobs: Bool { !running || queueRunning }

    // MARK: Discs (D-469, D-484)

    /// The request to show the Save from a Disc sheet; nil while it is closed. Set by the File menu, a drop or Open With.
    @Published fileprivate var discOpening: DiscOpening?

    /// True while the Black Bars in This Video sheet is showing (it is a state of the window's view, so the view reports it here).
    @Published fileprivate var blackBarsShowing = false

    /// Opens the Save from a Disc sheet, at the start (url nil) or on a disc image or folder. Does nothing while the sheet is already
    /// open, and says so plainly while another window of the app (a file's options, trim, chapters, black bars) is open.
    fileprivate func openDisc(_ url: URL?) {
        guard discOpening == nil else { return }
        guard editor == nil, trimming == nil, trimmingRemux == nil, chapterTarget == nil, !blackBarsShowing else {
            status = "Close the other window first, then open the disc."
            return
        }
        discOpening = DiscOpening(url: url)
    }

    /// What the sheet needs from this window: whether jobs may be added, which file names are taken, and the adding itself.
    fileprivate var discHost: DiscQueueHost {
        DiscQueueHost(
            canAdd: { [unowned self] in self.canChangeWaitingJobs },
            takenNames: { [unowned self] folder in self.takenNames(in: folder, reserved: self.reservedDestinations, listing: true) },
            add: { [unowned self] requests in self.addDiscJobs(requests) })
    }

    /// Adds the sheet's disc jobs to the waiting queue, all or none. Returns nil when all were added, otherwise one plain
    /// sentence naming the first problem; nothing is added then. A disc job never replaces a file or moves anything to the Bin.
    fileprivate func addDiscJobs(_ requests: [DiscQueueRequest]) -> String? {
        guard canChangeWaitingJobs else { return "Jobs cannot be added while a job runs from a tab. Wait for it to finish." }
        var jobs: [QueuedRemux] = []
        var files = queuedFiles
        var keys = reservedDestinations
        for request in requests {
            let job = QueuedRemux(source: request.source.queueURL, folder: request.folder,
                                  destinationKey: OutputNamer.reservationKey(folder: request.folder, name: request.outputName),
                                  trashesSourceAfterExport: false, settingsSummary: request.settingsSummary,
                                  arguments: request.arguments, replacesOriginal: false, outputName: request.outputName,
                                  jobKind: .discSave)
            if let file = QueueJobRules.clash(new: job.files, existing: files) { return QueueJobRules.clashMessage(file) }
            if let words = claimRefusal(claimWants(job)) { return words }
            if keys.contains(job.destinationKey) { return "\(job.outputName) is already being saved by a job in the queue." }
            keys.insert(job.destinationKey)
            files.append(job.files)
            jobs.append(job)
        }
        for job in jobs { reservedDestinations.insert(job.destinationKey) }
        pendingJobs.append(contentsOf: jobs)
        askTimeMachineSoon(for: jobs)
        if queueRunning {
            updateQueueProgress()
        } else {
            status = jobs.count == 1 ? "1 disc job was added to the queue." : "\(jobs.count) disc jobs were added to the queue."
        }
        return nil
    }

    /// The Joining tab's clip list, folder and name cannot be changed: a join runs from the tab, or its check is being made.
    fileprivate var joinTabLocked: Bool { joining || joinChecking }

    /// The Metadata tab cannot be used. It can when nothing runs, or when a queue runs beside it. A join run from its tab,
    /// a metadata save or look-up that runs at once, and tool setup keep it locked, as before.
    fileprivate var metadataLocked: Bool { running ? !(queueRunning && !joining) || metadataReading : metadataReading }

    /// Whether a waiting job may move one place up (-1) or down (1): never past the job that is running, and never so
    /// that a file is moved to the Trash or replaced before a job that still reads it.
    func canMovePendingJob(_ id: UUID, by offset: Int) -> Bool {
        guard canChangeWaitingJobs, let index = pendingJobs.firstIndex(where: { $0.id == id }) else { return false }
        // The running job stands first in the list the rules look at, so nothing can be moved in front of it.
        let first = activeJob.map { [$0.files] } ?? []
        return QueueJobRules.canMove(first + pendingJobs.map(\.files), from: index + first.count, by: offset,
                                     running: !first.isEmpty)
    }

    /// Moves a waiting job one place.
    func movePendingJob(_ id: UUID, by offset: Int) {
        guard canMovePendingJob(id, by: offset), let index = pendingJobs.firstIndex(where: { $0.id == id }),
              let changed = QueueJobRules.moved(pendingJobs, from: index, by: offset) else { return }
        pendingJobs = changed
    }

    /// Takes a waiting job back to the tab it was set up on and lets go of its name. Adding it again asks every question
    /// again, so what is shown stays what is approved (D-315).
    func editPendingJob(_ id: UUID) {
        guard !running, !inspecting, let job = pendingJobs.first(where: { $0.id == id }) else { return }
        // A job kept from last time has lost the screens it was set up on: it can be run, moved or removed.
        if job.restored {
            status = "\(job.name) was kept from last time and cannot be edited. Remove it and add the file again to change it."
            return
        }
        switch job.jobKind {
        case .remux: editRemuxJob(job)
        case .join: editJoinJob(job)
        case .metadataSave: editMetadataJob(job)
        // The copy belongs to its file's own job; edit that one.
        case .iamfCopy: break
        // A queued look-up has no screen of its own to go back to (D-401).
        case .lookupTag:
            status = "\(job.name) is a look-up and tag job and cannot be edited. Remove it and add the file again to change it."
        // A disc job has no screen to go back to either (D-469).
        case .discSave:
            status = "\(job.name) is a disc job and cannot be edited. Remove it and open the disc again to change it."
        }
    }

    /// Back to the Remux list, with its options. Its IAMF copy goes with it, because the options ask for it again.
    private func editRemuxJob(_ job: QueuedRemux) {
        guard !sources.contains(job.source) else {
            status = "\(job.name) is already in the Input Files list. Remove it there first."
            return
        }
        guard job.inspection != nil else { return }
        // A section typed in the other unit could not come back, and the file would be queued whole.
        if TrimUnitSwitch.restore(jobUnit: job.trimUnit, currentUnit: joinUnit, hasSection: job.trimRange != nil,
                                  typedSections: typedTrimSections) == .leaveOut {
            status = "The trim section of \(job.name) was typed in the other unit (Time/Frame). Change the unit back, then press Edit."
            return
        }
        for paired in pendingJobs where paired.id == job.id || (paired.jobKind == .iamfCopy && paired.source == job.source) {
            removePendingJob(paired.id)
        }
        restore(job)
        tab = .remuxing
        status = "\(job.name) is back in the list. Add it to the queue again when it is ready."
    }

    /// Back to the Metadata tab, with the changes as they were.
    private func editMetadataJob(_ job: QueuedRemux) {
        guard let setup = job.metadataSetup else { return }
        // Unsaved changes there are never thrown away without asking.
        if metadataDraft.hasEdits {
            let alert = NSAlert()
            alert.messageText = "Discard the changes in the Metadata tab?"
            alert.informativeText = "The tab holds changes that are not saved. The changes of this job take their place."
            alert.addButton(withTitle: "Keep Editing")
            alert.addButton(withTitle: "Discard Them")
            guard alert.runModal() == .alertSecondButtonReturn, !running else { return }
        }
        removePendingJob(job.id)
        pendingMetadata = nil
        metadataSource = job.source
        let draft = MetadataDraft()
        draft.fields = setup.fields
        draft.tracks = setup.tracks
        draft.trackProperties = setup.trackProperties
        draft.custom = setup.custom
        draft.marks = setup.marks
        draft.editing = true
        metadataDraft = draft
        metadataDocument = setup.document
        metadataStatus = "These changes are back from the queue. Save them or add them to the queue again."
        tab = .metadata
    }

    /// Back to the Joining tab.
    private func editJoinJob(_ job: QueuedRemux) {
        guard let setup = job.joinSetup else { return }
        // The tab's own sections are replaced, so only the Remux tab's typed sections count.
        let typed = remuxRanges.values.filter { !($0.start + $0.end).trimmingCharacters(in: .whitespaces).isEmpty }.count
        let cut = setup.ranges.values.contains { !($0.start + $0.end).trimmingCharacters(in: .whitespaces).isEmpty }
        let unit = TrimUnitSwitch.restore(jobUnit: setup.unit, currentUnit: joinUnit, hasSection: cut, typedSections: typed)
        if unit == .leaveOut {
            status = "The sections of this join were typed in the other unit (Time/Frame). Change the unit back, then press Edit."
            return
        }
        // Clips already there are never thrown away without asking.
        if !joinList.isEmpty {
            let alert = NSAlert()
            alert.messageText = "Replace the clips in the Joining tab?"
            alert.informativeText = "The clips now listed there are cleared and the clips of this job take their place. Your files are not changed."
            alert.addButton(withTitle: "Keep the Clips")
            alert.addButton(withTitle: "Replace Them")
            guard alert.runModal() == .alertSecondButtonReturn, !running else { return }
        }
        removePendingJob(job.id)
        clearJoinClips()
        if unit == .putBackInJobUnit { joinUnit = setup.unit }
        joinFormat = setup.format
        joinFolder = setup.folder
        joinList = setup.clips
        joinRanges = setup.ranges
        joinAuro = setup.auro
        joinTypedName = setup.typedName
        joinSelection = setup.clips.first?.id
        joinedFile = nil
        joinInformation = []
        // As when clips are added: the Auro-3D menus and checks.
        let files = setup.clips.map(\.url)
        readAuroTracks(files)
        detectAuro(files)
        tab = .joining
        status = "The join is back in the Joining tab. Add it to the queue again when it is ready."
    }

    /// Look at a job that stopped for a detail that was not on the agreed list. The person can run it again with those
    /// details added to what it may leave out, or close the review. Nothing was saved by the stopped job.
    /// - Parameter stopped: id of the stopped-job record. Shows a dialog; on "run again" the job is re-queued at the front with those details added to what it may leave out (so the person has agreed to them).
    func review(_ stopped: UUID) {
        // Find the record.
        guard let review = stoppedReviews.first(where: { $0.id == stopped }) else { return }
        // A queued join held for its sound drift is answered with the same box a watched join shows (D-498).
        if !review.drift.isEmpty { reviewDrift(review); return }
        // Output format from the destination file's extension.
        let format = URL(fileURLWithPath: review.job.destinationKey).pathExtension.uppercased()
        // Items that can be agreed; some losses cannot be (the dialog then offers no Run Again).
        let agreeable = review.items.allSatisfy(\.canBeAgreed)
        // Build the dialog text, including whether the original will be moved or replaced.
        let message = LossNotice.reviewMessage(
            name: review.job.name, format: format, items: review.items,
            // true if the job trashes or replaces the source after export.
            movesOriginal: review.job.trashesSourceAfterExport || review.job.replacesOriginal,
            replaces: review.job.replacesOriginal)
        // Show the dialog; true when the person chose to run again.
        let runAgain = LossDialog.stoppedJob(message: message, items: review.items, canRunAgain: agreeable,
                                             // lets the dialog open the log folder.
                                             onOpenLog: openLogs)
        // Stop when declined or when something started meanwhile; jobAdding returns nil if the arguments cannot be extended.
        guard runAgain, !running,
              let arguments = LossNotice.jobAdding(review.items, to: review.job.arguments) else { return }
        // Copy of the stopped job to change.
        var job = review.job
        // New worker arguments with the details added to the leave-out list.
        job.arguments = arguments
        // Running total of agreed details, shown in messages.
        job.agreedCount = LossNotice.ids(review.items).count + review.job.agreedCount
        // It goes first, so it must not take away a file a waiting job needs, and its name must still be free.
        if let file = QueueJobRules.orderProblem(([job] + pendingJobs).map(\.files)) {
            status = QueueJobRules.clashMessage(file)
            return
        }
        if reservedDestinations.contains(job.destinationKey) {
            status = "A job in the queue now uses the name \(job.outputName). Remove that job first."
            return
        }
        if let words = claimRefusal(claimWants(job)) {
            status = words
            return
        }
        // The job goes back to the front of the queue, and its output name is reserved again.
        // Reserve the output name again.
        reservedDestinations.insert(job.destinationKey)
        // Put it first in the queue.
        pendingJobs.insert(job, at: 0)
        // The record is finished.
        stoppedReviews.removeAll { $0.id == stopped }
        // Tell the person.
        status = "\(job.name) is back at the front of the queue without those details."
    }

    /// Answers the sound drift question of a queued join that was held for review (D-498). Input: the held review. Shows the same box as a join the
    /// person watches. Join anyway puts the job at the front of the queue with exactly those figures agreed; Choose MKV and Cancel save nothing and
    /// leave the job in the list (the person can remove it with the cross).
    private func reviewDrift(_ review: StoppedReview) {
        // Not while a job is running, and only with the box answered.
        guard !running else { status = "Wait for the running jobs to finish, then review this join."; return }
        switch approveSoundDrift(review.drift) {
        case .joinAnyway:
            // Exactly these figures are agreed; the worker still refuses a drift above them and the caps.
            guard let arguments = argumentsAgreeing(review.job.arguments, to: review.drift) else {
                status = "The join could not be set up with your agreement. Nothing was saved."
                return
            }
            var job = review.job
            job.arguments = arguments
            // It goes first, so it must not take away a file a waiting job needs, and its name must still be free.
            if let file = QueueJobRules.orderProblem(([job] + pendingJobs).map(\.files)) {
                status = QueueJobRules.clashMessage(file)
                return
            }
            if reservedDestinations.contains(job.destinationKey) {
                status = "A job in the queue now uses the name \(job.outputName). Remove that job first."
                return
            }
            if let words = claimRefusal(claimWants(job)) {
                status = words
                return
            }
            // The output name is reserved again and the job goes first.
            reservedDestinations.insert(job.destinationKey)
            pendingJobs.insert(job, at: 0)
            stoppedReviews.removeAll { $0.id == review.id }
            status = "\(job.name) is back at the front of the queue, agreeing to the sound drift."
        case .chooseMKV:
            status = "Nothing was saved. Add the join again with MKV as the format to keep the sound exact."
        case .cancel:
            status = "Nothing was saved."
        }
    }

    /// Remove a stopped job from the list without running it again.
    /// Removes the record; nothing runs.
    func dismissReview(_ stopped: UUID) {
        // Filter out the matching record.
        stoppedReviews.removeAll { $0.id == stopped }
    }

    /// Open a file whose lookup was held in the Metadata tab and start the manual lookup, where a match can be
    /// picked, another name searched or an ID entered.
    /// - Parameter held: the held lookup record (file path and name). Refuses while busy; if the file moved, an error shows in queueResult.
    func resolveHeld(_ held: HeldLookup) {
        // Do nothing while other work runs.
        guard !running, !inspecting, !joining, !loadingDrop else { return }
        // The held file's location.
        let url = URL(fileURLWithPath: held.path)
        // The file may have been moved since.
        guard FileManager.default.fileExists(atPath: url.path) else {
            // Show why nothing happened.
            queueResult = "The file \(held.file) is no longer at \(url.path)."
            return
        }
        // Switch to the tab where a match can be picked.
        tab = .metadata
        // Load the file; this starts a read that sets `running`.
        setMetadataSource(url)
        // Take it off the held list.
        heldLookups.removeAll { $0.id == held.id }
        // Wait for the read, off the caller's turn.
        Task { @MainActor in
            // Wait for the reading of the file to finish, then start the lookup the person asked for.
            // Poll every 0.1 s (100_000_000 ns).
            while running { try? await Task.sleep(nanoseconds: 100_000_000) }
            // Start the lookup the person asked for.
            searchAndTag()
        }
    }

    /// Remove a held lookup from the list without opening it.
    func dismissHeld(_ held: UUID) {
        // Filter out by identifier.
        heldLookups.removeAll { $0.id == held }
    }

    /// Reveal the folder containing worker and diagnostic logs.
    /// Errors (such as no permission) are shown in the status line.
    func openLogs() {
        // Where logs are kept.
        let folder = WorkerDiagnostics.folder
        // Folder creation can fail.
        do {
            // Create it if missing, so Finder has something to open; intermediate folders too.
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            // NSWorkspace opens the folder in Finder.
            NSWorkspace.shared.open(folder)
        // Report failure.
        } catch {
            // Human-readable message.
            status = error.localizedDescription
        }
    }

    /// Reveal the folders where successful output files were published.
    /// Opens each folder once per call; no folder is opened when no job has finished.
    func openOutput() {
        // Folders of the last successful outputs.
        for folder in lastOutputFolders {
            // Show in Finder.
            NSWorkspace.shared.open(folder)
        }
    }

    /// The remux worker script (remux_helper.py) inside the app bundle, or nil if the bundle lacks it.
    private var engine: URL? {
        // Look up by resource name inside the running app's bundle.
        Bundle.main.url(forResource: "remux_helper", withExtension: "py")
    }

    /// Whether Advanced can be used for this input file now: nothing running or inspecting, and a video file (MKV, MP4 or MOV).
    /// - Parameter source: the listed input file.
    /// - Returns: true when the Advanced button and menu item should be enabled for it.
    func canAdvanced(_ source: URL) -> Bool {
        // Not while busy, and the worker must exist; only video files are handled.
        !running && !inspecting && engine != nil && isSupportedMedia(source, MediaTypes.video)
    }

    /// Open the interactive worker for one input file: it goes through every choice for this file only, one question
    /// at a time, then starts straight away (it does not use the Batch Defaults or the file's own options, and cannot be queued).
    /// - Parameter source: the listed input file to go through.
    func advanced(_ source: URL) {
        // Not while busy, and the worker must exist.
        guard !running, !inspecting, let script = engine else { return }
        // Advanced handles MKV, MP4 and MOV only.
        guard isSupportedMedia(source, MediaTypes.video) else {
            // Say so.
            status = "Advanced works with MKV, MP4 and MOV files."
            return
        }
        // Lock the interface.
        running = true
        // Reset the bar.
        progressValue = 0
        // Start a clean log.
        transcript = ""
        // Show the file name.
        status = source.lastPathComponent
        // Run asynchronously.
        Task {
            // Run the worker; the closure ignores line-by-line output.
            let success = await run(script, arguments: [source.path], name: source.lastPathComponent) { _ in }
            // Result message.
            status = success ? "Ready for another file." : "The operation failed. See the Run Log."
            // Unlock.
            running = false
        }
    }

    /// Let the user select one local file for MediaInfo inspection.
    /// Opens a file chooser for the Properties tab.
    func choosePropertiesSource() {
        // Not while a read or a drop is in progress.
        guard !readingProperties, !loadingDrop else { return }
        // Standard chooser.
        let picker = NSOpenPanel()
        // Title.
        picker.title = "Choose a file to inspect"
        // Files only.
        picker.canChooseDirectories = false
        // One file.
        picker.allowsMultipleSelection = false
        // Start in the folder of the file shown now (nil starts in the default place).
        picker.directoryURL = propertiesSource?.deletingLastPathComponent()
        // Cancel returns.
        guard picker.runModal() == .OK, let source = picker.url else { return }
        // Cancel any older waiting file.
        pendingProperties = nil
        // Read it.
        inspectProperties(source)
    }

    /// A single file added to Remuxing or Joining is also the file Properties and Metadata show next.
    /// Stores a pending file for each tab that can show it; they read it when opened (see showPendingFile).
    private func offerToFileTabs(_ source: URL) {
        // Properties accepts any supported media.
        pendingProperties = source
        // Metadata accepts video only (default types).
        if isSupportedMedia(source) { pendingMetadata = source }
    }

    /// Read the waiting file when its tab is open. Waiting until then avoids work nobody looks at.
    /// Decides, per tab, whether a file waiting from another tab can be shown now. Properties reads it at once unless a read runs; Metadata is more careful so unsaved edits and running jobs are never disturbed.
    private func showPendingFile() {
        // Properties tab is in view, idle, and a file is waiting.
        if tab == .properties, !readingProperties, let source = pendingProperties {
            // Take the file off the waiting slot so it is read once.
            pendingProperties = nil
            // Start reading it.
            inspectProperties(source)
        // Metadata tab in view with a waiting file.
        } else if tab == .metadata, let source = pendingMetadata {
            // Unsaved edits are never replaced.
            // Unsaved edits are never replaced, so the waiting file is dropped instead.
            if metadataDraft.editing {
                // Forget the waiting file.
                pendingMetadata = nil
            // The same file is already open; nothing to do.
            } else if source == metadataSource && metadataDocument != nil {
                // Forget it.
                pendingMetadata = nil
            // Idle: safe to load the file now.
            } else if !running, !inspecting, !joining, !loadingDrop {
                // Keep the Run Log, which may describe the job that just finished.
                // Load it, keeping the log text of the job that just ended.
                setMetadataSource(source, keepingLog: true)
            } else {
                // Busy: leave the file waiting and tell the person it will be read later.
                metadataStatus = "\(source.lastPathComponent) will be read when the current task finishes."
            }
        }
    }

    /// Wait until the current change has finished, so a job about to start keeps priority.
    /// Runs showPendingFile after the caller finishes its own change, so a job about to start keeps priority.
    private func showPendingFileSoon() {
        // An unstructured Task schedules the call for the next turn of the main actor instead of running it inline.
        Task { showPendingFile() }
    }

    /// Open a listed file on the Properties tab.
    /// - Parameter source: the file to show. The Properties tab reads it when it appears (see showPendingFile).
    fileprivate func showProperties(of source: URL) {
        // Put the file in the waiting slot.
        pendingProperties = source
        // Switch tabs.
        tab = .properties
    }

    /// True when an edit or a queued or running job still refers to this picture folder.
    private func chapterFolderInUse(_ folder: URL) -> Bool {
        func uses(_ document: ChapterDocument?) -> Bool { ChapterPictureFolder.folder(of: document)?.path == folder.path }
        // A job counts by its own folder, which for a job read back from the saved queue is not in `chapters`.
        func usesJob(_ job: QueuedRemux?) -> Bool { job?.pictureFolder?.path == folder.path }
        return editedChapters.values.contains { uses($0) } || pendingJobs.contains { usesJob($0) } || aloneNext.contains { usesJob($0) } || usesJob(activeJob)
            // A job stopped for review is held only in this list until Run Again puts it back in the queue, so its pictures must stay.
            || stoppedReviews.contains { usesJob($0.job) }
    }

    /// Removes the picture folder a chapter list carried, unless an edit or a job still uses it (a queued job is never left without its pictures).
    fileprivate func releaseChapterFolder(of document: ChapterDocument?) {
        releaseChapterFolder(at: ChapterPictureFolder.folder(of: document))
    }

    /// The same for a known folder (a job read back from the saved queue knows its folder, not its chapters).
    fileprivate func releaseChapterFolder(at folder: URL?) {
        guard let folder, !chapterFolderInUse(folder) else { return }
        ChapterPictureFolder.release(folder)
    }

    /// Open a listed file on the Metadata tab.
    /// Open the chapter editor on a file: to edit its own chapters (Metadata) or the chapters its remux will write.
    /// NOTE: the doc line above ("Open a listed file on the Metadata tab.") is stale or misplaced; it belongs to showMetadata(of:) below.
    /// - Parameters: source the file; forRemux true to edit the chapters the next remux will write, false to edit the file's own chapters in place. Does nothing while busy or when the worker is missing.
    fileprivate func showChapters(of source: URL, forRemux: Bool) {
        // The chapter editor runs the worker, so it needs the script and an idle app.
        guard let script = engine, !running, !inspecting, !joining else { return }
        // The editor claims its file, so one another copy is using is not opened (D-326).
        if let words = claimRefusal([.init(path: source.path, role: .editor, what: "the chapter editor")]) {
            status = words
            transcript.append(words + "\n")
            return
        }
        ThisCopy.exportEnvironment()
        // Remux mode: edits are kept with the file and applied to the new output.
        if forRemux {
            // The output format decides which chapter kinds can be written.
            let format = (overrides[source] ?? options).format
            // Setting this value opens the editor sheet; existing carries chapters edited earlier for this file.
            let memory = blankMemories[source] ?? BlankRemovalMemory()
            blankMemories[source] = memory
            chapterTarget = ChapterTarget(source: source, purpose: .newOutput(format), script: script,
                                          // earlier edits, if any.
                                          existing: editedChapters[source], pictureChoice: chapterPictureChoice[source],
                                          // The chapters whose removal was undone stay.
                                          blankMemory: memory)
        } else {
            // In-place mode: saving rewrites the file itself (the original goes to Trash).
            var target = ChapterTarget(source: source, purpose: .replaceFile, script: script, existing: nil)
            // Save replaces the file, so it asks the queue at Save time (a job may have been added since the editor opened).
            // Weak self so the editor does not keep the workflow alive.
            target.queueClash = { [weak self] file in
                // No workflow, no queue to ask.
                guard let self else { return nil }
                // The file is read and replaced, as a queued job that replaces it would.
                return QueueJobRules.clash(new: QueueFiles(inputs: [file], removes: [file]), existing: self.queuedFiles + self.stoppedReviews.map(\.job.files))
                    .map(QueueJobRules.clashMessage)
            }
            chapterTarget = target
        }
    }

    /// What the editor decided. Chapters for a remux are kept with the file; a saved file is read again.
    /// Called when the chapter editor closes.
    fileprivate func finishChapters(_ target: ChapterTarget, _ outcome: ChapterOutcome) {
        // Close the sheet.
        chapterTarget = nil
        // closed: nothing to do; saved: the files changed on disk; use: chapters kept for the next remux.
        switch outcome {
        // Cancelled.
        case .closed:
            // Swift needs a statement in each case.
            break
        // Files were rewritten.
        case .saved(let files):
            // Re-read the file on screen if it was one of those changed.
            if let shown = metadataSource, files.contains(shown) { viewMetadata(afterSave: "Chapters saved. The previous file is in Trash.") }
        // The person chose to use these chapters for a remux.
        case .use(let document, let pictures):
            // Pattern match on the enum; store only for remux editing.
            if case .newOutput = target.purpose {
                // The per-file picture choice goes with this file only (nil: the setting applies again).
                chapterPictureChoice[target.source] = pictures
                // The list the file had before: its picture folder goes when nothing else uses it (a queued job may).
                let old = editedChapters[target.source]
                editedChapters[target.source] = document
                releaseChapterFolder(of: old)
            }
        }
    }

    /// Open a listed file on the Metadata tab.
    fileprivate func showMetadata(of source: URL) {
        // Waiting slot for the Metadata tab.
        pendingMetadata = source
        // Switch tabs.
        tab = .metadata
    }

    /// Measure the whole file in the background, replacing any earlier measurement.
    /// - Parameters: source the file; again true to force a new measurement even when the same one was made. Runs `media_analysis.py` in the background; its output lines are tagged MEEDYA_ANALYSIS_STATE= (one stage's state as JSON), MEEDYA_ANALYSIS= (text section as JSON string) and MEEDYA_ANALYSIS_FACTS= (JSON facts), and exit code 3 means some measurements failed.
    fileprivate func analyseProperties(_ source: URL, again: Bool = false) {
        // Which measurement stages the person chose, as the argument string for the script.
        let stages = analysisChoices.stages
        // Size and modification date tell a rewritten file from the one already measured.
        // File size and modification date, to notice a file that changed since it was measured.
        let attributes = try? FileManager.default.attributesOfItem(atPath: source.path)
        // Modification time as a number; 0 when unknown.
        let modified = (attributes?[.modificationDate] as? Date)?.timeIntervalSinceReferenceDate ?? 0
        // Text combining size and time as the file's version stamp.
        let version = "\(attributes?[.size] ?? "") \(modified)"
        // Identifies this measurement: file, version and stages.
        let key = [source.path, version, stages].joined(separator: "\n")
        // Switching the report detail must not repeat a measurement already made.
        // The same measurement is not repeated unless forced.
        guard again || key != analysisKey else { return }
        // Stop any earlier measurement first.
        stopAnalysis()
        // Remember what is being measured.
        analysisKey = key
        // Not finished yet.
        analysisFinished = false
        // Clear old results.
        analysisSections = []
        // Forget the earlier run's stages.
        analysisProgress = AnalysisProgress()
        // Clear old facts.
        scanDocuments = []
        // Redraw the report without measurements.
        refreshPropertiesModel()
        // No stages chosen means nothing to run.
        guard !stages.isEmpty else { return }
        // The analysis script sits beside the main worker.
        guard let script = engine?.deletingLastPathComponent().appendingPathComponent("media_analysis.py") else {
            // Say it is missing.
            analysisStatus = "The app bundle is missing the file analysis."
            return
        }
        // New run number; output from older runs is ignored by comparing it.
        analysisRun += 1
        // This run's number.
        let current = analysisRun
        // The analysis process.
        let process = Process()
        // Its output channel.
        let output = Pipe()
        // System Python 3.
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // -u turns off output buffering so progress lines arrive at once.
        process.arguments = ["-B", "-u", script.path, source.path, stages]
        // The app's environment with the FFmpeg choice (D-434).
        process.environment = FFmpegChoiceSetting.workerBase()
        // Collect output.
        process.standardOutput = output
        // Collect errors too.
        process.standardError = output
        // Initial status.
        analysisStatus = "Starting the whole-file analysis…"
        // Starting may fail.
        do {
            // Launch.
            try process.run()
        // Launch failed.
        } catch {
            // Report it.
            analysisStatus = "The analysis could not start: \(error.localizedDescription)"
            return
        }
        // Close our copy of the write end so reading ends when the process does.
        try? output.fileHandleForWriting.close()
        // Keep it so it can be stopped.
        analysisProcess = process
        // Read the output asynchronously.
        Task {
            // Last unrecognised output line, shown if the analysis fails.
            var problem = ""
            // Reading lines can throw.
            do {
                // AsyncSequence of lines from the pipe (async iteration).
                for try await line in output.fileHandleForReading.bytes.lines {
                    // Output from a replaced or stopped measurement is ignored.
                    // A newer or stopped run owns the state now; stop reading.
                    guard current == analysisRun else { return }
                    // Where one stage has got to.
                    if line.hasPrefix("MEEDYA_ANALYSIS_STATE="),
                       let report = try? JSONDecoder().decode(AnalysisStageReport.self, from: Data(line.dropFirst("MEEDYA_ANALYSIS_STATE=".count).utf8)) {
                        // The stage rows and the time left.
                        analysisProgress.apply(report, now: Date().timeIntervalSinceReferenceDate)
                        // The same in one line, for the report's status text.
                        analysisStatus = analysisProgress.summary
                    // A finished section of text, JSON-encoded as a string.
                    } else if line.hasPrefix("MEEDYA_ANALYSIS="),
                              // Decode the JSON string.
                              let text = try? JSONDecoder().decode(
                                // decode a plain string from the bytes after the tag.
                                String.self, from: Data(line.dropFirst("MEEDYA_ANALYSIS=".count).utf8)) {
                        // Keep the section.
                        analysisSections.append(text)
                    // Structured figures for the grouped view.
                    } else if line.hasPrefix("MEEDYA_ANALYSIS_FACTS="),
                              // Decode them.
                              let document = try? JSONDecoder().decode(PropScanDocument.self, from: Data(line.dropFirst("MEEDYA_ANALYSIS_FACTS=".count).utf8)) {
                        // The same figures as the text, put into each track's section of the grouped view.
                        // Keep them.
                        scanDocuments.append(document)
                        // Rebuild the report with them.
                        refreshPropertiesModel()
                    // Anything else is an unexpected line.
                    } else {
                        // Keep it as the likely cause of a failure.
                        problem = line
                    }
                }
            // The pipe read failed.
            } catch {
                // Keep the message.
                problem = error.localizedDescription
            }
            // Waiting off the main actor stops a newer measurement from starting underneath this one.
            // Wait for exit on a background thread so the main actor is not blocked.
            await Task.detached { process.waitUntilExit() }.value
            // Ignore if replaced meanwhile.
            guard current == analysisRun else { return }
            // Finished means exit status 0.
            analysisFinished = process.terminationStatus == 0
            // Map the exit code to a message.
            switch process.terminationStatus {
            // Success: no message.
            case 0: analysisStatus = ""
            // The report names what failed. Choosing the file again measures it again.
            // The script's code for partial failure; the report lists what failed.
            case 3: analysisStatus = "Some measurements failed. See the report below."
            // Any other code is a failure; include the last odd line.
            default: analysisStatus = "The analysis failed. \(problem)"
            }
            // Release the process.
            analysisProcess = nil
            // The stages are only listed while they run.
            analysisProgress = AnalysisProgress()
        }
    }

    /// Stop the current measurement and the tool it is running.
    /// by user true shows "Analysis stopped." (a deliberate stop); false clears the message (a silent restart).
    fileprivate func stopAnalysis(by user: Bool = false) {
        // Invalidates output still arriving from the old run.
        analysisRun += 1
        // Send the process a terminate signal if one exists.
        analysisProcess?.terminate()
        // Forget it.
        analysisProcess = nil
        // No stages are running any more.
        analysisProgress = AnalysisProgress()
        // Message only for a deliberate stop.
        analysisStatus = user ? "Analysis stopped." : ""
    }

    /// True while a measurement process exists.
    var analysing: Bool { analysisProcess != nil }

    /// Let the app delegate end a measurement before quitting.
    /// Also stops a Properties read, not only the measurement.
    func stopMeasuring() {
        // Stop the measurement.
        stopAnalysis()
        // Invalidate the reader's output.
        propertiesRun += 1
        // Stop the reader process.
        propertiesProcess?.terminate()
        // Forget it.
        propertiesProcess = nil
    }

    /// Read the file with the worker's --properties command (FFprobe, MediaInfo and our own checks, D-192) and show each
    /// revision as it arrives. A file already read and unchanged is shown again without reading it.
    /// - Parameters: source the file; changingDetail true when only the report detail level changed (then the measurement is not restarted). Results: propertiesBase (quick report, revisions 1, 2...), propertiesProgress and propertiesStatus. The cached report is reused when file size and modification time are unchanged.
    fileprivate func inspectProperties(_ source: URL, changingDetail: Bool = false) {
        // One read at a time.
        guard !readingProperties else { return }
        // Only a regular file (not a folder or device) can be read.
        guard source.isFileURL, (try? source.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else {
            // Say so.
            propertiesStatus = "Choose a regular media file."
            return
        }
        // This is the file shown.
        propertiesSource = source
        // Put it first in the history of recent files, drop duplicates and keep 20.
        propertiesHistory = Array(([source] + propertiesHistory.filter { $0 != source }).prefix(20))
        // Clear any old message.
        propertiesStatus = ""
        // Choosing a file again retries a measurement that was stopped or failed.
        // Start the whole-file measurement; it is retried when it did not finish and only the file (not the detail) changed.
        analyseProperties(source, again: !changingDetail && !analysisFinished && !analysing)
        // Size and modification date.
        let values = try? source.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        // Text stamp used to tell whether the file changed.
        let stamp = "\(values?.fileSize ?? -1) \(values?.contentModificationDate?.timeIntervalSinceReferenceDate ?? 0)"
        // A report kept from before is shown again if the stamp matches.
        if let kept = propertiesKept[source], kept.stamp == stamp {
            // Use it.
            propertiesBase = kept.model
            // Redraw.
            refreshPropertiesModel()
            // Maybe another file is waiting.
            showPendingFile()
            // Nothing to read.
            return
        }
        // Clear the old report.
        propertiesBase = nil
        // Redraw as empty.
        refreshPropertiesModel()
        // The worker is needed.
        guard let script = engine else {
            // Say it is missing.
            propertiesStatus = "The app bundle is missing its worker."
            return
        }
        // Initial progress text.
        propertiesProgress = "Starting…"
        // Block other reads.
        readingProperties = true
        // New run number.
        propertiesRun += 1
        // This run's number; stale output is ignored by comparing it.
        let current = propertiesRun
        // Path of the MediaInfo tool bundled in the app.
        let mediaInfo = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/mediainfo")
        // Read asynchronously.
        Task {
            // Failure message, empty if none.
            var failure = ""
            // Launching can throw.
            do {
                // Start the worker with the file, MediaInfo and the build text.
                let (process, output) = try PropertiesWorker.launch(script: script, source: source, mediaInfo: mediaInfo, build: appVersionDetail)
                // Keep it so it can be stopped.
                propertiesProcess = process
                // Read the worker's lines as they arrive.
                for try await line in PropertiesWorker.lines(output.fileHandleForReading) {
                    // Stale run: leave the loop.
                    guard current == propertiesRun else { break }
                    // Classify each line.
                    switch PropertiesLine.parse(line) {
                    // The worker wrote a report revision to a file at this path.
                    case .file(let path):
                        // Load it on a background thread at user-initiated priority.
                        if let model = await Task.detached(priority: .userInitiated, operation: { PropertiesWorker.load(path) }).value {
                            // Check again after the wait.
                            guard current == propertiesRun else { break }
                            // Show this revision.
                            propertiesBase = model
                            // Redraw.
                            refreshPropertiesModel()
                        }
                    // Progress text.
                    case .status(let text): propertiesProgress = text
                    // An error line.
                    case .error(let text): failure = text
                    // Other text counts as a failure only if not empty.
                    case .other(let text): if !text.isEmpty { failure = text }
                    }
                }
                // Wait for the process to end.
                await Task.detached { process.waitUntilExit() }.value
                // A non-zero exit with no report and no message gets a general one.
                if failure.isEmpty, process.terminationStatus != 0, propertiesBase == nil { failure = "The file could not be read." }
            // Launch or read failed.
            } catch {
                // Keep the message.
                failure = error.localizedDescription
            }
            // Stale: do nothing further.
            guard current == propertiesRun else { return }
            // Release.
            propertiesProcess = nil
            // Clear progress.
            propertiesProgress = ""
            // Show the failure only when no report arrived.
            propertiesStatus = propertiesBase == nil ? failure : ""
            // Keep the report (revision 2 or later is the complete one) for reuse.
            if let model = propertiesBase, model.revision >= 2 {
                // Store with the stamp.
                propertiesKept[source] = (stamp, model)
                // Drop kept reports for files no longer in the history.
                for old in propertiesKept.keys where !propertiesHistory.contains(old) { propertiesKept[old] = nil }
            }
            // Allow reads again.
            readingProperties = false
            // A newer file may have been added while this one was being read.
            // Show a file that arrived meanwhile.
            showPendingFile()
        }
    }

    /// Select one eligible Metadata input through the native picker.
    /// Opens the file chooser for the Metadata tab; not while busy.
    func chooseMetadataSource() {
        // Busy or cancelled: stop. The first selected file is used.
        guard !metadataLocked, !inspecting, !joining, !loadingDrop,
              let source = selectMedia(multiple: false).first else { return }
        // Load it.
        setMetadataSource(source)
    }

    /// Set the selected file and immediately start reading its embedded metadata.
    /// keepingLog true leaves the Run Log text as it is.
    private func setMetadataSource(_ source: URL, keepingLog: Bool = false) {
        // Beside a running queue only a file that no waiting or running job uses may be opened (D-315, D-326).
        if running, queueFilesUse(source) {
            metadataStatus = "\(source.lastPathComponent) is used by a job in the queue. Open it here when that job has finished, "
                + "or remove the job from the queue."
            return
        }
        // Clear any waiting file.
        pendingMetadata = nil
        // This is the file.
        metadataSource = source
        // Read its tags.
        viewMetadata(keepingLog: keepingLog)
    }

    /// Read local file and track tags without loading catalog credentials.
    /// - Parameters: message text to show on success (for example after a save); keepingLog true keeps the Run Log. Runs the worker with --metadata-inspect, which reads tags only and does not use catalog credentials.
    func viewMetadata(afterSave message: String = "", keepingLog: Bool = false) {
        // Only when idle (or while a queue runs, see below) and a file is chosen.
        guard !metadataLocked, !inspecting, !joining, !loadingDrop, let source = metadataSource else { return }
        // Clear the old tags so stale values are not shown.
        metadataDocument = nil
        // The worker is needed.
        guard let script = engine else {
            // Say it is missing.
            metadataStatus = "Could not read metadata. The app bundle is missing its worker."
            return
        }
        // A queue is running: the tags are read in their own process, which shares nothing with the running job (the busy
        // flag, the Run Log, the estimator and the Stop button stay the running job's own).
        if queueRunning {
            metadataReading = true
            metadataStatus = "Reading metadata…"
            Task {
                let result = await runSeparately(script, arguments: ["--metadata-inspect", source.path],
                                                 name: source.lastPathComponent)
                let document = result.lines.last { $0.hasPrefix("MEEDYA_METADATA=") }.flatMap {
                    try? JSONDecoder().decode(MetadataDocument.self,
                                              from: Data($0.dropFirst("MEEDYA_METADATA=".count).utf8))
                }
                let success = result.succeeded && document != nil
                metadataStatus = success ? message : "Could not read metadata. The tags could not be read. See the Run Log."
                metadataDraft = MetadataDraft()
                metadataDocument = success ? document : nil
                metadataReading = false
            }
            return
        }
        // Lock the interface while reading.
        running = true
        // Start a new log unless a message follows a save or the log is kept.
        if message.isEmpty && !keepingLog { transcript = "" }
        // Progress message.
        metadataStatus = "Reading metadata…"
        // Run asynchronously.
        Task {
            // Filled by the worker callback.
            var document: MetadataDocument?
            // Run the worker; metadata: receives the parsed tags and the last closure ignores progress.
            let success = await run(script, arguments: ["--metadata-inspect", source.path],
                                    // names the log entry and stores the tags.
                                    name: source.lastPathComponent, metadata: { document = $0 }) { _ in }
            // On success show the message, otherwise point to the log.
            metadataStatus = success && document != nil ? message : "Could not read metadata. See the Run Log."
            // A failed read after a save keeps the save message in front.
            if !message.isEmpty && (!success || document == nil) { metadataStatus = message + " " + metadataStatus }
            // Fresh edit state for the file just read.
            metadataDraft = MetadataDraft()
            // Keep the tags only on success.
            metadataDocument = success ? document : nil
            // Unlock.
            running = false
        }
    }

    /// The replace confirmation or the folder choice, and the request the worker reads. "Save" and "Add to Queue" both
    /// come here, so they cannot ask differently. Nil on Cancel.
    private func askMetadataSave(_ document: MetadataDocument, source: URL, fields: [String: String], tracks: [String: String],
                                 trackProperties: [String: [String: String]], custom: [String: String],
                                 marks: [String: String], replaceOriginal: Bool)
        -> (destination: String?, edits: String)? {
        // Folder for the package, or nil when replacing the original.
        let destination: String?
        // Replace mode.
        if replaceOriginal {
            // Some files cannot be replaced safely.
            guard document.replaceAllowed else { return nil }
            // Ask first because the original is moved.
            let confirmation = NSAlert()
            // Headline.
            confirmation.messageText = "Replace the original file?"
            // Body: where it is saved, where the original goes, what stays.
            confirmation.informativeText = "Save the verified edits at the current path for \(source.lastPathComponent). The original will move to the system Trash. Existing sidecars will stay as they are."
            // Warning icon.
            confirmation.alertStyle = .warning
            // First button is the default, so Return cancels.
            confirmation.addButton(withTitle: "Cancel")
            // Destructive-style second button.
            confirmation.addButton(withTitle: "Replace Original").hasDestructiveAction = true
            // Stop unless the second button was chosen.
            guard confirmation.runModal() == .alertSecondButtonReturn else { return nil }
            // No folder needed.
            destination = nil
        // Package mode.
        } else {
            // Folder chooser.
            let picker = NSOpenPanel()
            // Title.
            picker.title = "Choose where to save the tagged copy"
            // Explains the name of the new folder.
            picker.message = "The package is saved in a new folder named “\(source.deletingPathExtension().lastPathComponent) - library package”."
            // Folders only.
            picker.canChooseFiles = false
            // Folders only.
            picker.canChooseDirectories = true
            // Allow making one.
            picker.canCreateDirectories = true
            // Start next to the file.
            picker.directoryURL = source.deletingLastPathComponent()
            // Cancel returns.
            guard picker.runModal() == .OK, let folder = picker.url else { return nil }
            // The chosen folder.
            destination = folder.path
        }
        // The changes as one value: the document revision protects against editing stale tags.
        let edits = MetadataEdits(revision: document.revision, fields: fields, tracks: tracks,
                                  // per-track properties, destination and mode.
                                  trackProperties: trackProperties, destination: destination, replaceOriginal: replaceOriginal,
                                  meedyaMeta: custom.isEmpty && marks.isEmpty ? nil
                                      : MetadataEdits.CustomEdits(file: custom, tracks: marks))
        // Encode as JSON for the worker.
        guard let data = try? JSONEncoder().encode(edits) else {
            // Say so.
            metadataStatus = "Could not prepare the metadata changes."
            return nil
        }
        return (destination, String(decoding: data, as: UTF8.self))
    }

    /// Keeps a metadata save in the queue (D-313, D-315). It saves exactly as the buttons beside it do: a new copy, or the
    /// original replaced only after the same confirmation, asked now.
    fileprivate func queueMetadataSave(_ document: MetadataDocument, fields: [String: String], tracks: [String: String],
                                       trackProperties: [String: [String: String]], custom: [String: String],
                                       marks: [String: String], replaceOriginal: Bool) {
        // Metadata jobs may be added while a queue runs (D-315 point 7); the running job is not disturbed.
        guard canChangeWaitingJobs, !metadataReading, !inspecting, !joining, let source = metadataSource else { return }
        if replaceOriginal && !document.replaceAllowed { return }
        let files = QueueFiles(inputs: [source], removes: replaceOriginal ? [source] : [])
        // Said before any question.
        if let file = QueueJobRules.clash(new: files, existing: queuedFiles) {
            metadataStatus = QueueJobRules.clashMessage(file)
            return
        }
        guard let request = askMetadataSave(document, source: source, fields: fields, tracks: tracks,
                                            trackProperties: trackProperties, custom: custom, marks: marks,
                                            replaceOriginal: replaceOriginal),
              canChangeWaitingJobs else { return }
        // The new copy is a folder named after the file, the name the worker uses.
        let folder = request.destination.map { URL(fileURLWithPath: $0, isDirectory: true) } ?? source.deletingLastPathComponent()
        let name = replaceOriginal ? source.lastPathComponent
            : source.deletingPathExtension().lastPathComponent + " - library package"
        let key = OutputNamer.reservationKey(folder: folder, name: name)
        // Nothing is ever written over, and no two jobs take one name (D-143).
        if !replaceOriginal && FileManager.default.fileExists(atPath: folder.appendingPathComponent(name).path) {
            metadataStatus = "\(name) is already in that folder. Choose another folder."
            return
        }
        if reservedDestinations.contains(key) {
            metadataStatus = "A job in the queue already saves \(name) there."
            return
        }
        if let words = claimRefusal([.init(path: source.path, role: .source, what: "a metadata save"),
                                     .init(path: folder.appendingPathComponent(name).path, role: .output, what: "a metadata save")]) {
            metadataStatus = words
            return
        }
        reservedDestinations.insert(key)
        let changed = MetadataMarks.summary(fieldCount: custom.count, marks: marks)
        let metadataJob = QueuedRemux(source: source, folder: folder, destinationKey: key, trashesSourceAfterExport: false,
                                       settingsSummary: (replaceOriginal ? "Metadata · replaces the original (old file to Trash)"
                                                                         : "Metadata · tagged copy and sidecars")
                                           + (changed.isEmpty ? "" : " · " + changed),
                                       arguments: ["--metadata-edit", source.path], replacesOriginal: replaceOriginal,
                                       outputName: name, jobKind: .metadataSave,
                                       metadataSetup: MetadataSetup(document: document, fields: fields, tracks: tracks,
                                                                    trackProperties: trackProperties, custom: custom,
                                                                    marks: marks, edits: request.edits,
                                                                    protectsUnchecked: AudioSettings.protectsUnchecked))
        pendingJobs.append(metadataJob)
        askTimeMachineSoon(for: [metadataJob])
        // The changes are now with the job.
        metadataDraft.resetEdits()
        metadataStatus = "\(source.lastPathComponent): the changes were added to the queue."
        // While a queue runs the status line is the running job's; its bar and "n of m" line count the longer queue.
        if queueRunning { updateQueueProgress() } else { status = metadataStatus }
    }

    /// Adds a look-up and tag job to the queue for each chosen file (D-401). It asks twice: which files, then which folder the
    /// library packages are saved in. Each file is its own row, so each can fail, be stopped or be put back on its own, and
    /// nothing is looked up until the queue reaches the row. The original files are never changed.
    func queueLookups() {
        guard canChangeWaitingJobs, !inspecting, !loadingDrop else { return }
        // Refused at once, before any question, when the person has switched every catalog off for both kinds of video.
        let store = UserDefaults.standard
        if CatalogChoices.providers(episode: true, in: store)?.isEmpty == true,
           CatalogChoices.providers(episode: false, in: store)?.isEmpty == true {
            metadataStatus = "Tick at least one catalog in Settings, Catalogs, under Automatic Lookup."
            return
        }
        let chosen = selectMedia(multiple: true, types: MediaTypes.video)
        guard !chosen.isEmpty, canChangeWaitingJobs else { return }
        let picker = NSOpenPanel()
        picker.title = "Choose where to save the library packages"
        picker.message = "Each file gets its own folder named after it."
        picker.prompt = "Choose"
        picker.canChooseFiles = false
        picker.canChooseDirectories = true
        picker.canCreateDirectories = true
        picker.allowsMultipleSelection = false
        guard picker.runModal() == .OK, let folder = picker.url, canChangeWaitingJobs else { return }
        var added: [QueuedRemux] = []
        var refused: [String] = []
        var seen: [URL] = []
        for file in chosen {
            // The same checks as every other kind of job: type, name, the queue, and other copies of the app.
            let name = LookupQueueRules.packageName(file)
            let key = OutputNamer.reservationKey(folder: folder, name: name)
            let reason = LookupQueueRules.refusal(
                file: file, alreadyChosen: seen, folder: folder,
                folderHas: { FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path) },
                isReserved: { reservedDestinations.contains(OutputNamer.reservationKey(folder: folder, name: $0)) },
                existing: queuedFiles + added.map(\.files))
                ?? claimRefusal([.init(path: file.path, role: .source, what: "a look-up and tag"),
                                 .init(path: folder.appendingPathComponent(name).path, role: .output, what: "a look-up and tag")])
            seen.append(file)
            if let reason {
                refused.append(reason)
                continue
            }
            let request: [String: String] = ["source": file.path, "destination": folder.path]
            guard let data = try? JSONSerialization.data(withJSONObject: request, options: [.sortedKeys]) else {
                refused.append("\(file.lastPathComponent) could not be prepared.")
                continue
            }
            reservedDestinations.insert(key)
            let job = QueuedRemux(source: file, folder: folder, destinationKey: key, trashesSourceAfterExport: false,
                                  settingsSummary: "Look up & tag · catalogs from Settings · tagged copy and sidecars",
                                  arguments: ["--metadata-lookup", String(decoding: data, as: UTF8.self)],
                                  outputName: name, jobKind: .lookupTag)
            added.append(job)
            // Claims are taken as each job joins the list, so the next file in this choice sees them.
            pendingJobs.append(job)
        }
        if !added.isEmpty { askTimeMachineSoon(for: added) }
        let summary = added.isEmpty ? "No files were added to the queue."
            : added.count == 1 ? "1 file was added to the queue." : "\(added.count) files were added to the queue."
        metadataStatus = summary
        if queueRunning { updateQueueProgress() } else { status = summary }
        if !refused.isEmpty {
            let alert = NSAlert()
            alert.messageText = refused.count == 1 ? "1 file was not added" : "\(refused.count) files were not added"
            alert.informativeText = refused.joined(separator: "\n")
            alert.addButton(withTitle: "OK")
            alert.runModal()
        }
    }

    /// Confirm same-path replacement or choose a package destination before invoking the verified editor.
    /// Two modes. replaceOriginal true: after a confirmation, the verified edits are written at the current path and the original goes to the Trash. Otherwise: a new library package folder is written where the person picks and the original is untouched. The worker is run with --metadata-edit and the edits as JSON.
    fileprivate func saveMetadata(_ document: MetadataDocument, fields: [String: String], tracks: [String: String],
                                  trackProperties: [String: [String: String]], custom: [String: String],
                                  marks: [String: String], replaceOriginal: Bool) {
        // Only when idle with a file and the worker.
        guard !running, !inspecting, !joining, let script = engine, let source = metadataSource else { return }
        // Never replace a file a waiting job still needs.
        if replaceOriginal, let file = QueueJobRules.clash(new: QueueFiles(inputs: [source], removes: [source]),
                                                           existing: queuedFiles) {
            metadataStatus = QueueJobRules.clashMessage(file)
            return
        }
        guard let request = askMetadataSave(document, source: source, fields: fields, tracks: tracks,
                                            trackProperties: trackProperties, custom: custom, marks: marks,
                                            replaceOriginal: replaceOriginal) else { return }
        // Lock the interface.
        running = true
        // New log.
        transcript = ""
        // Message names the mode.
        metadataStatus = replaceOriginal ? "Verifying edits before replacing the original…" : "Exporting a verified library package…"
        // Run asynchronously.
        Task {
            // Run the worker with the edits JSON as its input.
            let success = await run(script, arguments: ["--metadata-edit", source.path],
                                    // the JSON text.
                                    name: source.lastPathComponent, metadataEdits: request.edits) { _ in }
            // Unlock.
            running = false
            // Replaced: read the file again to show the saved tags.
            if success && replaceOriginal {
                // Re-read with a message.
                viewMetadata(afterSave: "Edits saved at the original path. The previous file is in Trash.")
            // Package exported.
            } else if success {
                // Clear the edit state; the source file did not change.
                metadataDraft.resetEdits()
                // Say so.
                metadataStatus = "Library package exported. The original file is unchanged."
            // Failure.
            } else {
                // Point to the log.
                metadataStatus = "Could not save the edits. See the Run Log below."
            }
        }
    }

    /// Run standalone catalog lookup and report whether its package was saved.
    /// Runs the worker with --metadata; success clears the status, failure points to the Run Log.
    func searchAndTag() {
        // Only when idle with a file and the worker.
        guard !running, !inspecting, !joining, !loadingDrop, let script = engine, let source = metadataSource else { return }
        // Lock.
        running = true
        // New log.
        transcript = ""
        // Progress message.
        metadataStatus = "Looking up metadata for \(source.lastPathComponent)…"
        // Run asynchronously.
        Task {
            // Run the worker; its lookup saves a package on success.
            let success = await run(script, arguments: ["--metadata", source.path], name: source.lastPathComponent) { _ in }
            // Clear on success, else point to the log.
            metadataStatus = success ? "" : "The metadata operation failed. See the Run Log."
            running = false
        }
    }

    /// A remux or join can be stopped. Tool setup and metadata work cannot.
    /// Waiting for tools to be set up and reading metadata cannot be stopped, so the Stop control is disabled for them; stopping is also refused while a stop is already under way.
    var canStop: Bool { running && !stopping && (activeJob != nil || joining) }

    /// Ask, then end the running remux or join. The worker removes what it had not finished.
    /// Confirms with the person first (Keep Running is the default button) and does nothing when stopping is not possible. If the job changed while the question was open it asks again about the new one.
    func stopJob() {
        // Nothing stoppable is running.
        guard canStop else { return }
        // Remember which job the question is about.
        let job = activeJob?.id
        // Standard confirmation dialog.
        let alert = NSAlert()
        // Headline names what would stop.
        let isJoin = joining || activeJob?.jobKind == .join
        // A job of a queue run goes back to the front of the queue.
        let queued = queueProgress?.includesWaitingJobs == true
        let isTags = activeJob?.jobKind == .metadataSave || activeJob?.jobKind == .lookupTag
        let isDisc = activeJob?.jobKind == .discSave
        alert.messageText = isJoin ? "Stop joining?" : isTags ? "Stop saving the tags?" : isDisc ? "Stop saving from the disc?" : "Stop this remux?"
        // Body: what is removed and what is kept; a stopped remux puts a waiting job back at the front and stops the queue.
        alert.informativeText = isJoin
            // Text for a join.
            ? "The unfinished joined file is removed. Your clips are not changed."
                + (queued ? " The job goes back to the front of the queue, and the queue stops." : "")
            : isTags
            ? "The unfinished copy is removed and your file is not changed. The job goes back to the front of the queue, "
                + "and the queue stops."
            : isDisc
            ? "The unfinished file is removed. The disc is not changed."
                + (queued ? " The job goes back to the front of the queue, and the queue stops." : "")
            // Text for a remux.
            : "The unfinished output is removed and your source file is not changed. A queued job goes back to "
                // Second half of the remux text.
                + "the front of the queue, and the queue stops."
        // First button is the default, so Return does not stop anything.
        alert.addButton(withTitle: "Keep Running")
        // Second button confirms.
        alert.addButton(withTitle: "Stop")
        // The job may have ended while the question was open.
        // The dialog is modal; work may have finished meanwhile, so canStop is checked again.
        guard alert.runModal() == .alertSecondButtonReturn, canStop else { return }
        // A different job is running now (the queue moved on).
        guard activeJob?.id == job else {
            // That job ended while the question was open. Ask about the one running now.
            // Ask again about the job now running; scheduled rather than called so this call finishes first.
            Task { stopJob() }
            // Do not stop the new job on the old answer.
            return
        }
        // Do the stop.
        stopRunningJob()
    }

    /// Ends the running worker process. The worker removes its unfinished output when it receives the termination signal. Also used when quitting.
    private func stopRunningJob() {
        // A waiting lookup question is dropped with a skip first, so the worker never waits for an answer that cannot come (D-305).
        dropCatalogQuestion()
        // Lets the run loop treat the ending as a stop, not a failure.
        stopRequested = true
        // Disables the Stop control.
        stopping = true
        // Shown until the process has ended.
        status = "Stopping…"
        // Send a terminate signal only if a process is really running.
        if let worker = stoppableWorker, worker.isRunning { worker.terminate() }
    }

    // MARK: The unsure-lookup question (D-305)

    /// True when the question may be shown now: one is open and no other sheet of the main window is up.
    var catalogSheetVisible: Bool {
        // A question is open, the other sheets of the main window are closed and no countdown or leftover question holds the gate.
        // (No check of the countdown/leftover gate: those only begin when no run is active, and a question is open only during a
        // run, so they can never be up together; reading the gate here would also not refresh the window when it frees.)
        catalogAsk.question != nil && chapterTarget == nil && editor == nil && trimmingRemux == nil && trimming == nil
    }

    /// Writes one answer line to the running worker. A worker that has already ended is ignored: the write fails quietly
    /// because the descriptor has SIGPIPE switched off.
    private func sendCatalogLine(_ line: String) { try? catalogAnswerHandle?.write(contentsOf: Data(line.utf8)) }

    /// Keeps the status line and the attention signals in step with a question opening or closing.
    private func catalogQuestionChanged(wasOpen: Bool, arrival: CatalogQuestionState.Arrival? = nil) {
        // Open now?
        let isOpen = catalogAsk.question != nil
        // Just opened: remember the status and show the waiting words.
        if isOpen && !wasOpen { statusBeforeQuestion = status; status = Self.questionStatus }
        // Just closed: put the status back unless something else has already changed it.
        else if !isOpen && wasOpen {
            if status == Self.questionStatus, let before = statusBeforeQuestion { status = before }
            statusBeforeQuestion = nil
        }
        // A fresh question, with the app behind another one: ask for attention, never take the front.
        if arrival == .opened, let question = catalogAsk.question { askForAttention(file: question.file) }
    }

    /// Bounces the Dock icon until the person comes back and posts one notification, but only when the app is not in front.
    /// Never activates the app or raises its window.
    private func askForAttention(file: String) {
        // The person is already looking at the app.
        guard !NSApplication.shared.isActive else { return }
        // A critical request bounces until the app is used.
        NSApplication.shared.requestUserAttention(.criticalRequest)
        // No notification without a bundle identifier.
        guard Bundle.main.bundleIdentifier != nil else { return }
        // The one notification.
        let content = UNMutableNotificationContent()
        // Words.
        content.title = InstanceSlots.notificationPrefix(number: ThisCopy.number) + "A lookup needs your answer: \(file)"
        // A calm sound.
        content.sound = .default
        // Deliver at once.
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    /// The person answered the open question from the sheet.
    func answerCatalogQuestion(_ answer: CatalogAnswer) {
        // Was one open, and what is the line?
        let wasOpen = catalogAsk.question != nil
        // A stale or impossible answer gives nil and changes nothing.
        guard let line = catalogAsk.answer(answer) else { return }
        // Tell the worker.
        sendCatalogLine(line)
        // Update the status line.
        catalogQuestionChanged(wasOpen: wasOpen)
    }

    /// Drops the open question without an answer. The worker is sent a skip first so it never waits for nothing.
    private func dropCatalogQuestion() {
        // Was one open?
        let wasOpen = catalogAsk.question != nil
        // The skip line, when a question was waiting.
        if let skip = catalogAsk.dropWithoutAnswer() { sendCatalogLine(skip) }
        // Update the status line.
        catalogQuestionChanged(wasOpen: wasOpen)
    }

    /// Ends the answer channel when a run ends, by any route: skips what is waiting, forgets the question and closes the input.
    private func endCatalogChannel(token: String) {
        // Only this run's channel (a later run has its own token).
        guard catalogAsk.token == token else { return }
        // Skip anything waiting, then forget the run.
        dropCatalogQuestion()
        // Forget the token and numbers.
        catalogAsk.finish()
        // No more answers can be sent.
        catalogAnswerHandle = nil
    }

    /// How many trim sections (Remuxing and Joining together) hold typed text. A section with both ends blank is "no trim" and does not count.
    fileprivate var typedTrimSections: Int {
        // Counts the non-blank sections of both tabs.
        let blank = { (text: String) in text.trimmingCharacters(in: .whitespaces).isEmpty }
        // Remuxing sections, then Joining sections.
        return remuxRanges.values.filter { !(blank($0.start) && blank($0.end)) }.count
            + joinRanges.values.filter { !(blank($0.start) && blank($0.end)) }.count
    }

    /// The one place the shared Time/Frame unit changes (both tabs' pickers call it). When sections are typed it asks first ("This clears the trim sections you typed. Switch / Cancel"); Cancel leaves the unit and the sections as they were. When the unit does change, both tabs' sections are cleared together, so a number typed in one unit is never read in the other (#440).
    fileprivate func changeTrimUnit(to unit: String) {
        // What the shared rule says about this pick.
        switch TrimUnitSwitch.decide(current: joinUnit, requested: unit, typedSections: typedTrimSections) {
        // Same unit again: nothing to do.
        case .nothing: return
        // Nothing typed: switch, and drop any blank leftovers.
        case .switchNow: break
        // Typed text: ask first.
        case .askFirst:
            // The confirmation.
            let alert = NSAlert()
            // Headline.
            alert.messageText = TrimUnitSwitch.title
            // Body.
            alert.informativeText = TrimUnitSwitch.message
            // Warning icon.
            alert.alertStyle = .warning
            // First button is the default, so Return switches only when the person means it: Switch is first, Cancel second.
            alert.addButton(withTitle: TrimUnitSwitch.switchButton)
            // Cancel keeps everything.
            alert.addButton(withTitle: TrimUnitSwitch.cancelButton)
            // Cancel: the unit and sections stay; tell the picker to redraw with the old unit.
            guard alert.runModal() == .alertFirstButtonReturn else { objectWillChange.send(); return }
        }
        // Both tabs' sections mean something else in the other unit, so both are cleared together.
        remuxRanges = [:]
        // Joining sections too.
        joinRanges = [:]
        // The new unit.
        joinUnit = unit
    }

    /// Put a stopped single remux back in the list, with the options it had.
    /// Used after a stop so the person can start the file again without adding it again. Does nothing when the file is already listed or has no kept inspection.
    private func restore(_ job: QueuedRemux) {
        // Already listed, or nothing to restore from.
        guard !sources.contains(job.source), let inspection = job.inspection else { return }
        // Back in the list.
        sources.append(job.source)
        // Its facts.
        inspections[job.source] = inspection
        // Its own sheet, if it had one.
        overrides[job.source] = job.override
        // Its ALAC choice.
        alacOverrides[job.source] = job.alacOverride
        // The name the person typed.
        customNames[job.source] = job.typedName
        // Chapters edited for it, unless newer ones are there.
        if editedChapters[job.source] == nil { editedChapters[job.source] = job.chapters }
        // The per-file picture choice comes back with it, unless a newer one is there.
        if chapterPictureChoice[job.source] == nil { chapterPictureChoice[job.source] = job.chapterPictures }
        // Its pictures folder is still in use (the sweep must keep it).
        if let folder = job.pictureFolder { ChapterPictureFolder.markOpen(named: folder.lastPathComponent) }
        // The trim comes back too: without it the file would be queued whole, and a replace option could then replace the original.
        // The section comes back only in the unit it was typed in (#440): the shared rule decides.
        switch TrimUnitSwitch.restore(jobUnit: job.trimUnit, currentUnit: joinUnit, hasSection: job.trimRange != nil,
                                      typedSections: typedTrimSections) {
        // No section to put back.
        case .noSection: break
        // Same unit: as it was.
        case .putBack: remuxRanges[job.source] = job.trimRange
        // Different unit but nothing typed: the job's unit is adopted, so nothing is read in the wrong unit.
        case .putBackInJobUnit: joinUnit = job.trimUnit; remuxRanges[job.source] = job.trimRange
        // Different unit with other sections typed: left out, and said so.
        case .leaveOut:
            // Shown where the stop result is shown.
            status = "The trim section of \(job.name) was typed in another unit (Time/Frame) than the one now chosen, so it was not put back. Trim it again."
        }
        // Auro-3D check for files with lossless sound.
        if hasLosslessAudio(job.source) { detectAuro([job.source]) }
    }

    /// Resets both stop flags once the stopped job has been dealt with.
    private func clearStop() {
        // No stop pending.
        stopRequested = false
        // Stop control usable again.
        stopping = false
    }

    /// Keep the Mac awake while any work runs (a join, a remux, a read of a file, an analysis), when the setting is on.
    /// The hold is let go as soon as nothing is running, and by `AwakeKeeper.releaseAll` as the app quits.
    /// Called whenever a working state changes; keeps or releases the hold.
    private func refreshAwake() {
        // Any kind of work keeps the Mac awake (if Settings allows; AwakeKeeper checks the setting).
        if running || joining || inspecting || readingProperties || analysisProcess != nil {
            // Take the hold once, not on every refresh.
            if awakeHold == nil {
                // The reason text appears in the system's power assertions list.
                awakeHold = AwakeKeeper.shared.hold("processing files")
                // Callback that tells the Run Log when the hold starts or ends; weak self avoids a reference cycle.
                AwakeKeeper.shared.say = { [weak self] line in
                    // After the Run Log is cleared for a new job, not before.
                    // The keeper may call from another thread; log lines must be added on the main thread.
                    DispatchQueue.main.async { self?.appendToTranscript(line + "\n") }
                }
            }
        // Nothing is running.
        } else {
            // Dropping the reference lets the keeper release the hold.
            awakeHold = nil
        }
    }

    /// Listen for the person asking for a logout, restart or shut down.
    /// Records the moment a logout, restart or shutdown was requested, so a job that ends at the same time does not start a second countdown (D-149).
    func watchForPowerOff() {
        // Register only once.
        guard powerObserver == nil else { return }
        // Observe the workspace notification centre (not the default one, where this notification is not posted).
        powerObserver = NSWorkspace.shared.notificationCenter.addObserver(
            // willPowerOffNotification is posted when the user asks to log out, restart or shut down.
            forName: NSWorkspace.willPowerOffNotification, object: nil, queue: .main) { [weak self] _ in
            // The block runs on the main queue; assumeIsolated tells Swift that, so the main-actor property can be set (it traps if that were untrue).
            MainActor.assumeIsolated { self?.powerOffAsked = Date() }
        }
    }

    /// Removes the observer added by watchForPowerOff.
    func stopWatchingPowerOff() {
        // Remove it only if one exists.
        if let powerObserver { NSWorkspace.shared.notificationCenter.removeObserver(powerObserver) }
        // Forget it.
        powerObserver = nil
    }

    /// What still holds work in the app, in words, or nil: nothing may be done to the Mac meanwhile (D-149).
    /// The words are used in the Run Log, so they read as the end of "because ...".
    fileprivate var finishBlocker: String? {
        // A job is still in progress.
        if running || joining || activeJob != nil { return "a job is still running" }
        // More jobs wait.
        if !pendingJobs.isEmpty { return "jobs are still waiting" }
        // Unsaved chapter work is held in a shared model.
        let chapters = ChapterEditorModel.unsavedWork
        // Unsaved or saving chapters, an open editor, or chapters kept for a remux.
        if chapters.dirty || chapters.saving != nil || chapterTarget != nil || !editedChapters.isEmpty {
            // Message.
            return "the chapter editor is open or has chapter changes that are not saved"
        }
        // Unsaved tag edits.
        if metadataDraft.editing || metadataDraft.hasEdits { return "metadata changes are not saved" }
        // A trim window or an options sheet for a file is open.
        if trimming != nil || editor != nil { return "a window for a file is open" }
        // Sleep, restart or shut down would end the other copy's work (D-326).
        if let other = ThisCopy.finishBlocker { return other }
        // Nothing is holding work.
        return nil
    }

    /// After the whole queue has run: count down, and then, only if the person chose it, sleep, restart or shut down.
    /// - Parameter outcome: how the queue ended (all done, some failed, stopped). The decision rules are in CompletionRules (D-149); this function carries them out. Nothing happens unless the person chose an action in Settings.
    fileprivate func finishQueue(_ outcome: QueueOutcome) async {
        // A one-off choice made for this run wins over the Settings choice.
        let choice = finishOverride ?? CompletionChoice.setting(in: UserDefaults.standard)
        // The one-off choice is used once.
        finishOverride = nil
        // Pure rules: returns skip (with a reason), or a countdown for an action. Also needs the Automation permission result.
        switch CompletionRules.decide(choice: choice, alsoIfFailed: CompletionChoice.alsoIfFailed(in: UserDefaults.standard),
                                      outcome: outcome, blocker: finishBlocker, permission: AutomationModel.checker()) {
        // Nothing to do; the reason (possibly empty) goes to the Run Log.
        case .skip(let why):
            // Log only a real reason.
            if !why.isEmpty { appendToTranscript(why + "\n") }
        // Sleep, restart or shut down was chosen and allowed.
        case .countdown(let chosen):
            // Record what is about to happen, for the person's trace.
            appendToTranscript("When the queue finished, the Mac was set to \(chosen.verb) after a countdown of \(CompletionRules.seconds) seconds.\n")
            // Show a cancellable countdown; also sends a notification if the app is in the background.
            let ending = await CompletionAlerts.countdown(chosen, announce: { self.announce("Queue finished", $0) })
            // Cancelled or interrupted: log the words and stop.
            guard ending == .go else { appendToTranscript(CountdownWindow.words(ending) + "\n"); return }
            // Looked at again: something may have been started or opened during the countdown.
            // Checked again: work may have started during the countdown.
            if let blocker = finishBlocker {
                // Log the reason.
                appendToTranscript("The Mac was left as it is, because \(blocker).\n")
                // Do nothing to the Mac.
                return
            }
            // Ask macOS to do the action (through Automation).
            let result = CompletionAlerts.perform(chosen)
            // Log the result in plain words.
            appendToTranscript(CompletionWords.result(chosen, result) + "\n")
            // For restart or shut down macOS may let apps cancel; sleep is immediate.
            if result == .done, chosen != .sleep {
                // macOS asks the other apps to save and the person may cancel there: say so if the Mac is still here.
                // Wait 90 seconds (90_000_000_000 ns). If this app is still running, the action did not happen.
                try? await Task.sleep(nanoseconds: 90_000_000_000)
                // Say so.
                appendToTranscript("The Mac has not \(chosen == .restart ? "restarted" : "shut down"): macOS or an app cancelled it.\n")
            }
        }
    }

    /// Ask for permission while the user is still at the app, before it is needed.
    /// Asks macOS for permission to show alerts and sounds, at a calm moment instead of when the first one is due.
    private func prepareNotifications() {
        // Notifications need a real app bundle; a bare binary has no identifier.
        guard Bundle.main.bundleIdentifier != nil else { return }
        // Ask once; the answer is remembered by macOS and the empty closure ignores it.
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    /// Tell the user a job ended, when they are using another app.
    /// - Parameters: title the notification headline; detail its text. Only when the app is not the active one, so the person is not told about what they are watching.
    private func announce(_ title: String, _ detail: String) {
        // Skip when the app is in front.
        guard !NSApplication.shared.isActive else { return }
        // Bounce the Dock icon once.
        NSApplication.shared.requestUserAttention(.informationalRequest)
        // No notification without a bundle identifier.
        guard Bundle.main.bundleIdentifier != nil else { return }
        // The notification's content.
        let content = UNMutableNotificationContent()
        // Headline.
        content.title = InstanceSlots.notificationPrefix(number: ThisCopy.number) + title
        // Body text.
        content.body = detail
        // Default alert sound.
        content.sound = .default
        // Without permission this does nothing, and the Dock icon still bounces.
        // Deliver at once (trigger nil); a random UUID makes each one a separate notification.
        UNUserNotificationCenter.current().add(
            // the request wraps the content and identifier.
            UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    /// Choose a new output folder without creating a queued job.
    /// Sets outputFolder; cancelling leaves it as it was.
    func chooseOutputFolder() {
        // Folder chooser.
        let picker = NSOpenPanel()
        // Title.
        picker.title = "Choose an output folder"
        // Folders only.
        picker.canChooseDirectories = true
        // No files.
        picker.canChooseFiles = false
        // Allow a new folder.
        picker.canCreateDirectories = true
        // Start at the current output folder.
        picker.directoryURL = outputFolder
        // Cancel returns.
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        // Use it.
        outputFolder = folder
    }

    /// A format of the same kind that keeps every recording detail, if this file can have one.
    /// Used to offer "Use X instead" when the chosen format would lose details. Returns the first candidate format that the file can have and that loses nothing, or nil (always nil for MKV sources).
    private func lossless(for source: URL) -> String? {
        // No other format keeps what an MKV remux of an MKV cannot: they hold far fewer Matroska details.
        // MKV sources are excluded (see the note above), and facts are needed.
        guard source.pathExtension.lowercased() != "mkv", let info = inspections[source] else { return nil }
        // The file's effective options.
        let selected = overrides[source] ?? options
        // Audio can be offered M4A; video MOV, then MP4.
        let candidates = selected.isAudio ? ["M4A"] : ["MOV", "MP4"]
        // First candidate the file can have whose lost-details list is empty.
        return candidates.first { info.formats(for: selected).contains($0) && info.lossItems(for: $0).isEmpty }
    }

    /// The details this file's job would not keep, each marked with the file's name.
    /// Each item copies the shared record with the file's name and path filled in, so one dialog can list several files.
    private func lossItems(for source: URL) -> [LossItem] {
        // No facts, no items.
        guard let info = inspections[source] else { return [] }
        // The effective options.
        let selected = overrides[source] ?? options
        // The worker's items, then the full-second-layer rows from the Dolby Vision choices (#582); map transforms each item.
        return (info.lossItems(for: selected.format) + selected.fullLayerLosses(for: info)).map { item in
            // Copy (the item is a value, so the original is unchanged).
            var named = item
            // File name for the list.
            named.file = source.lastPathComponent
            // Path to tell same-named files apart.
            named.path = source.path
            // The changed copy.
            return named
        }
    }

    /// Whether the job for this file replaces the original (the old file goes to the Trash), as `prepareJobs` decides.
    /// Same rule as prepareJobs uses, so the warning matches what will happen. False for audio and whole-file copies.
    private func replacesOriginal(_ source: URL) -> Bool {
        // Needs facts.
        guard let info = inspections[source] else { return false }
        // Effective options.
        let selected = overrides[source] ?? options
        // An audio file or a complete copy never replaces or trashes its original.
        // These never touch the original.
        if selected.isAudio || info.copiesWhole(selected.format) || selected.reencodesSound(for: info) { return false }
        // The IAMF sound inside the movie is always a new file, so nothing is replaced.
        if OptionRules.inMovieApplies(info.optionFacts(trimmed: trimRange(source) != nil), selected.choice()) { return false }
        // Only when Overwrite is on and the output has the source's own container.
        return selected.overwrite && info.container == selected.format
    }

    /// Whether the job for this file moves the original to the Trash or replaces it.
    /// Either replaced via Trash or trashed after export; same exclusions.
    private func movesOriginal(_ source: URL) -> Bool {
        // Needs facts.
        guard let info = inspections[source] else { return false }
        // Effective options.
        let selected = overrides[source] ?? options
        // Never.
        if selected.isAudio || info.copiesWhole(selected.format) || selected.reencodesSound(for: info) { return false }
        // The IAMF sound inside the movie is a new file: the original is neither replaced nor moved.
        if OptionRules.inMovieApplies(info.optionFacts(trimmed: trimRange(source) != nil), selected.choice()) { return false }
        // Replace, or the separate trash-source option.
        return replacesOriginal(source) || selected.trashSourceAfterExport
    }

    /// Show the list of details a file would not keep, read-only, from the file row's Review… button.
    /// Read-only: the person can only look and close; nothing is agreed here.
    func reviewLosses(for source: URL) {
        // The details this file would lose.
        let items = lossItems(for: source)
        // Nothing to show.
        guard !items.isEmpty else { return }
        // The format being saved.
        let format = (overrides[source] ?? options).format
        // Show the list dialog.
        LossDialog.review(title: "Details \(format) would not keep",
                          // The text names the file, format and count and says the original is unchanged.
                          message: "\"\(source.lastPathComponent)\" saved as \(format) would not keep \(LossNotice.detailsWord(items.count)). "
                              // the reassurance sentence.
                              + "Your original file is not changed.\n\n" + LossNotice.summary(items),
                          // no per-file headings are needed for one file.
                          items: items, headings: [:])
    }

    /// The warning under a file: what its format would not keep. Nil when nothing is lost.
    /// nil when the list is empty.
    func lossWarning(for source: URL) -> String? {
        // Builds the warning text from the format and items.
        LossNotice.fileWarning(format: (overrides[source] ?? options).format, items: lossItems(for: source))
    }

    /// The worst severity among a file's details, for the warning's symbol.
    /// The most serious item decides the symbol; a file with none shows the mildest one.
    func lossSymbol(for source: URL) -> String {
        // min with rank finds the most serious (lowest rank).
        (lossItems(for: source).map(\.severity).min { $0.rank < $1.rank } ?? .playback).symbol
    }

    /// Ask before any file loses a detail, such as where it was recorded or part of an MKV's structure. Each detail
    /// is listed with its value, what changes and how serious it is, and only the details shown are agreed to.
    /// Returns false to queue nothing.
    /// Side effect: agreedBySetting holds the files whose details were agreed by the saved choice. Returns true to go on.
    private func approveDetailLoss(_ files: [URL]) -> Bool {
        // Start empty for this round.
        agreedBySetting = []
        // Keep only files that would lose something, as (file, format, items).
        let affected = files.compactMap { source -> (URL, String, [LossItem])? in
            // This file's items.
            let items = lossItems(for: source)
            // nil drops the file from compactMap.
            return items.isEmpty ? nil : (source, (overrides[source] ?? options).format, items)
        }
        // Nothing lost anywhere: go on without asking.
        guard !affected.isEmpty else { return true }
        // All items from all files in one list ($0.2 is the third tuple member).
        let everything = affected.flatMap { $0.2 }
        // True if any job moves or replaces its original.
        let moves = affected.contains { movesOriginal($0.0) }
        // The remembered choice covers cosmetic details only, and never a job that moves or replaces the original.
        // The saved "continue and list" choice may cover cosmetic details, but never when an original moves.
        if LossNotice.agreedBySetting(everything, choice: LossNotice.cosmeticChoice(), movesOriginal: moves) {
            // Remember which files were covered.
            agreedBySetting = Set(affected.map(\.0))
            // No question needed.
            return true
        }
        // Number of details.
        let count = everything.count
        // Dialog text: one file by name, or a count of files.
        var message = affected.count == 1
            // One file.
            ? "\"\(affected[0].0.lastPathComponent)\" saved as \(affected[0].1) would not keep \(LossNotice.detailsWord(count))."
            // Several files.
            : "\(affected.count) files would not keep \(LossNotice.detailsWord(count)) between them."
        // Add the sentence about the Trash.
        if moves {
            // Says whether the original is replaced, and whether several files are involved.
            message += LossNotice.trashSentence(replaces: affected.count == 1 && replacesOriginal(affected[0].0),
                                                several: affected.count > 1)
        // Originals stay as they are.
        } else {
            // Singular or plural reassurance.
            message += affected.count == 1 ? " Your original file is not changed." : " Your original files are not changed."
        }
        // For each file, a format that keeps everything (or nothing).
        let others = affected.compactMap { lossless(for: $0.0) }
        // Switching is offered only when every file has such a format.
        // A full-second-layer loss comes from the Dolby Vision choices, not the format, so switching format would not remove it.
        let canSwitch = others.count == affected.count && !everything.contains { $0.kind == OptionRules.fullLayerKind }
        // The distinct formats, sorted so the text is stable.
        let formats = Array(Set(others)).sorted()
        // For the button, for example "MOV or MP4".
        let names = formats.joined(separator: " or ")
        // A detail that can never be agreed to leaves no way to go on without it: only a change of format, or Cancel.
        // False if any detail cannot be agreed to.
        let mayContinue = everything.allSatisfy(\.canBeAgreed)
        // Add the list of details.
        message += "\n\n" + LossNotice.summary(everything)
        // Explain why Continue is not offered.
        if !mayContinue { message += "\n" + LossNotice.notAgreeable }
        // Only a format whose own list of lost details is empty is offered, so this is true whenever it is said.
        // Mention the lossless format only when it is really offered.
        if canSwitch, let line = LossNotice.keepsAllLine(formats) { message += "\n" + line }
        // Paths, so files with the same name get distinguishing headings.
        let paths = affected.map { $0.0.path }
        // Map each path to its heading; uniquingKeysWith keeps the first if a path repeats (Dictionary(_:uniquingKeysWith:) otherwise traps on duplicates).
        let headings = Dictionary(affected.map {
            // path and heading text for each file.
            ($0.0.path, LossNotice.fileHeading(name: $0.0.lastPathComponent, path: $0.0.path, format: $0.1, among: paths))
        // first value wins.
        }, uniquingKeysWith: { first, _ in first })
        // Show the question; returns the choice and whether to remember it.
        let (answer, remember) = LossDialog.ask(
            title: "Some details cannot be kept", message: message, items: everything, headings: headings,
            // Button titles are nil when that choice is not offered.
            proceedTitle: mayContinue ? "Continue Without Them" : nil, switchTitle: canSwitch ? "Use \(names) Instead" : nil,
            // Remember is offered only for cosmetic details when no original moves.
            rememberOffered: LossNotice.mayRemember(everything, movesOriginal: moves))
        // Handle each possible answer.
        switch answer {
        // Queue nothing.
        case .cancel:
            // Tell the caller to stop.
            return false
        // Change each file to its lossless format.
        case .switchFormat:
            // Tuple destructuring; the other two parts are not needed.
            for (source, _, _) in affected {
                // Skip files with no such format.
                guard let format = lossless(for: source) else { continue }
                // Copy the effective options.
                var choice = overrides[source] ?? options
                // Change the format.
                choice.format = format
                // Save as the file's own options.
                overrides[source] = choice
            }
            // Go on with the new formats.
            return true
        // Go on with the loss.
        case .proceed:
            // Save the person's wish to continue with this kind of loss in future.
            if remember { UserDefaults.standard.set(LossNotice.continueAndList, forKey: LossNotice.choiceKey) }
            // Go on.
            return true
        }
    }

    /// Ask, for each recording that changes picture shape going into an MKV, which shape to declare, when the
    /// setting says to ask and the file has no choice of its own. Nil means the user cancelled.
    /// Returns answers keyed by file ("choose:N", with N counting from 1) for the worker, an empty dictionary when nobody needed asking, or nil on Cancel. Only MKV and WebM can declare one shape; MP4 and MOV keep every shape.
    private func askPictureShapes(_ files: [URL]) -> [URL: String]? {
        // Answers so far.
        var answers: [URL: String] = [:]
        // Each file in turn.
        for source in files {
            // Only files with more than one picture shape need a question.
            guard let info = inspections[source], let shapes = info.pictureShapes, shapes.count > 1 else { continue }
            // Effective options.
            let selected = overrides[source] ?? options
            // Only those formats; and only when the file has no choice of its own and Settings says "ask".
            guard ["MKV", "WEBM"].contains(selected.format),
                  // Continuation of the guard conditions above.
                  selected.pictureShape == nil, PictureShapeChoice.setting() == "ask" else { continue }
            // Question dialog.
            let alert = NSAlert()
            // Headline.
            alert.messageText = "\(source.lastPathComponent) changes picture shape"
            // Explains the limit.
            alert.informativeText = "MKV can state only one shape for the whole file. Which one should it state? "
                // what happens to the other part.
                + "The other part is kept, and a player will show it in the stated shape. MP4 and MOV keep every shape."
            // Pop-up menu of the shapes, 360 by 26 points.
            let menu = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 360, height: 26))
            // One menu item per shape with the times it is shown.
            for shape in shapes { menu.addItem(withTitle: "\(shape.name), shown at \(shape.times)") }
            // Put the menu inside the dialog.
            alert.accessoryView = menu
            // First (default) button.
            alert.addButton(withTitle: "Use This Shape")
            // Escape key triggers Cancel ("\u{1b}" is the Escape character).
            alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
            // Anything but the first button cancels the whole queueing.
            guard alert.runModal() == .alertFirstButtonReturn else { return nil }
            // Worker argument; the menu index is 0-based, the worker counts from 1.
            answers[source] = "choose:\(menu.indexOfSelectedItem + 1)"
        }
        // All answers.
        return answers
    }

    /// The channels to save, or nil for all of them. A choice that names every channel is the same as no choice.
    /// - Parameters: options the choices; info the file's facts. Returns the sorted channel numbers to save, or nil to save every channel.
    private static func chosenProgrammes(_ options: QueueOptions, _ info: QueueInspection) -> [Int]? {
        // Channel (programme) numbers the file has.
        let available = Set((info.programmes ?? []).map(\.number))
        // One channel or no choice means nothing to restrict.
        guard available.count > 1, let chosen = options.programmes else { return nil }
        // Chosen channels that actually exist in this file.
        let kept = chosen.intersection(available)
        // All channels or none counts as no restriction (nil); otherwise the sorted list.
        return kept == available || kept.isEmpty ? nil : kept.sorted()
    }

    /// The folder, name and problems of what a file in the list would be saved as with these options and this typed
    /// name, given the names already spoken for.
    /// - Parameters: source the file; chosen the options; typed the name the person typed (or nil); reserved names already taken by other jobs; listing true to read the whole folder (needed for case-insensitive collisions). Returns nil without inspection facts.
    fileprivate func plannedOutput(_ source: URL, options chosen: QueueOptions, typed: String?, reserved: Set<String>,
                                   listing: Bool = false) -> PlannedOutput? {
        // Needs facts.
        guard let info = inspections[source] else { return nil }
        // Audio and whole-file copies skip the video-only rules below.
        let plain = chosen.isAudio || info.copiesWhole(chosen.format)
        // A trimmed file is always a new file (D-156).
        // A trim is applied.
        let trimmed = !plain && trimRange(source) != nil
        // Replacing the original in the same folder: not for trims, only when overwriting and the container matches.
        // One shared rule (OptionRules.replacesInPlace): also a new file when the IAMF sound goes inside the movie (D-309, D-331).
        let replaces = !plain && !trimmed && OptionRules.replacesInPlace(
            facts: info.optionFacts(trimmed: trimRange(source) != nil), choice: chosen.choice(),
            isAudio: chosen.isAudio, reencodesSound: chosen.reencodesSound(for: info))
        // Folder the source is in.
        let sourceFolder = source.deletingLastPathComponent()
        // Replacing and the "same folder" setting use the source's folder; otherwise the chosen output folder, falling back to the source's folder.
        let folder = useSourceFolder || replaces ? sourceFolder : outputFolder ?? sourceFolder
        // Output extension.
        let ext = chosen.format.lowercased()
        // The replacement keeps the source's own name.
        if replaces {
            // Plan with that name.
            var plan = OutputNamePlan(name: source.lastPathComponent)
            // Another queued job already replaces this file.
            if reserved.contains(OutputNamer.reservationKey(folder: folder, name: plan.name)) {
                // Report it as an error so the file cannot be queued twice.
                plan.errors = ["Already queued for replacement."]
            }
            // The result for a replacement.
            return PlannedOutput(folder: folder, fileExtension: ext,
                                 // default name is the source's own.
                                 defaultStem: source.deletingPathExtension().lastPathComponent, plan: plan,
                                 // marks it as a replacement.
                                 replaces: true)
        }
        // Extra outputs that go beside the video (names are derived from its name).
        var derived: [String] = []
        // Package makes sidecar files.
        if !plain && chosen.package {
            // Package folder.
            derived.append("package")
        // MP4 and MOV keep subtitles as separate files.
        } else if !plain && chosen.includeSubtitles && ["MP4", "MOV"].contains(chosen.format) {
            // Subtitle sidecars.
            derived.append("subtitles")
        }
        // Television recordings can keep their data stream as a sidecar.
        if RemuxSettings.keepsDataSidecar && MediaTypes.television.contains(source.pathExtension.lowercased()) {
            // Data sidecar.
            derived.append("data")
        }
        // Which naming pattern applies: trims, same-format remuxes, audio exports and format conversions each have their own pattern in Settings.
        let workflow: OutputWorkflow = trimmed ? .trim : source.pathExtension.lowercased() == ext ? .remux
            : chosen.isAudio ? .audio : .convert
        // Names already in use in the folder plus those reserved by other jobs; listing reads the whole folder so a drive that ignores capitals is covered.
        let taken = takenNames(in: folder, reserved: reserved, listing: listing)
        // FAT and exFAT drives forbid more characters in names, so the naming rules are stricter there.
        let fat = OutputNameRules.isFAT(folder.path)
        // The name made from the pattern; derived outputs (package, subtitles, data) are kept clear of collisions too.
        let standard = OutputNamer.defaultPlan(
            // the person's naming pattern for this workflow.
            pattern: workflow.pattern(in: UserDefaults.standard),
            source: source.deletingPathExtension().lastPathComponent, extension: ext, folder: folder.path,
            // derived sidecar kinds, FAT rules and taken names.
            derived: derived, fat: fat,
            // The 3D word, only when the Settings option is on and the file is 3D (#451); empty otherwise.
            tag: ThreeDNameWordSetting.word(info: info.stereo?.value, choice: chosen.stereoscopic,
                                            fileName: source.lastPathComponent, on: ThreeDNameWordSetting.isOn && !chosen.isAudio),
            taken: taken)
        // Optional.map: when the person typed a name, plan with that name; otherwise fall through to the standard plan via ??.
        let plan = typed.map {
            // Checks the typed name for illegal characters and collisions.
            OutputNamer.typedPlan($0, extension: ext, folder: folder.path, derived: derived, fat: fat, taken: taken)
        // No typed name: use the standard plan.
        } ?? standard
        // defaultStem is the standard name without extension, shown as the field's placeholder.
        return PlannedOutput(folder: folder, fileExtension: ext, defaultStem: OutputNameRules.split(standard.name).stem,
                             plan: plan, replaces: false)
    }

    /// The names the files in the list would get if they were all queued now, each keeping clear of the others.
    /// Typed names are placed first, so that a default never takes a name the person asked for.
    /// Result: one PlannedOutput per file that has facts. Each usable name is reserved so two files in the list can never get the same name.
    fileprivate func plannedOutputs(_ files: [URL], listing: Bool = false) -> [URL: PlannedOutput] {
        // Names taken by jobs already in the queue.
        var reserved = reservedDestinations
        // The name of a join in progress also counts.
        if let joinReservation { reserved.insert(joinReservation) }
        // Results by source file.
        var planned: [URL: PlannedOutput] = [:]
        // Files with a typed name come first, so a default name can never take a name the person asked for.
        for source in files.filter({ customNames[$0] != nil }) + files.filter({ customNames[$0] == nil }) {
            // Plan with this file's effective options; skip files without facts.
            guard let output = plannedOutput(source, options: overrides[source] ?? options, typed: customNames[source],
                                             // the running set of reserved names.
                                             reserved: reserved, listing: listing) else { continue }
            // Reserve only names that can really be used.
            if output.plan.canUse {
                // Add this file's name to the reserved set.
                reserved.insert(OutputNamer.reservationKey(folder: output.folder, name: output.plan.name))
            }
            // Keep the plan.
            planned[source] = output
        }
        // All plans.
        return planned
    }

    /// For the options sheet, which shows the name for options not yet saved.
    /// Same planning, but with options not yet saved, so the sheet can show the name live.
    fileprivate func previewOutput(_ source: URL, options chosen: QueueOptions, typed: String?) -> PlannedOutput? {
        // Names already taken.
        var reserved = reservedDestinations
        // Include a join in progress.
        if let joinReservation { reserved.insert(joinReservation) }
        // Plan with the options as being edited.
        return plannedOutput(source, options: chosen, typed: typed, reserved: reserved)
    }

    /// Resolve file overrides, reserve unique destinations and snapshot the verified worker inputs.
    /// Turns the files ready to run into queue entries. Asks the person about lost details and picture shapes first, reserves each file's output name, and builds the JSON job the worker receives as one argument (`--job`). Returns [] when the person cancels or nothing is ready. Files that cannot be queued are explained in the status line and the Run Log and are left in the list.
    private func prepareJobs(_ ready: [URL]) -> [QueuedRemux] {
        // Nothing to do, or an inspection is running.
        guard !ready.isEmpty, !inspecting else { return [] }
        // The IAMF plan shown to the person was made under the Eclipsa Audio settings of that moment. If they have changed since,
        // the plan (exact or a loss) may be wrong, so the files are checked again under the current settings and nothing is
        // queued yet: the person presses Add to Queue again, and is asked about the plan that is true now (#502).
        let staleIAMF = ready.filter { iamfSettingsAreStale(for: $0) }
        if !staleIAMF.isEmpty {
            // A running queue owns the status line: it is left alone then and the Run Log carries the words (#542 item 3).
            let failedBefore = staleIAMF.filter { inspectionFailures.contains($0) }
            if !running {
                // A file whose last check failed would loop here for ever, so the words say what to do instead of "wait".
                status = failedBefore.isEmpty
                    ? "The Eclipsa Audio settings changed, so the files are being checked again. Add them to the queue once that finishes."
                    : "The Eclipsa Audio settings changed and \(failedBefore[0].lastPathComponent) could not be checked again. Use Retry, or change the settings back, then add it."
            }
            transcript.append("IAMF: the Eclipsa Audio settings changed after \(staleIAMF.count == 1 ? "1 file was" : "\(staleIAMF.count) files were") checked, so \(staleIAMF.count == 1 ? "it is" : "they are") being checked again. Nothing was queued.\n")
            inspect(staleIAMF)
            return []
        }
        // An output folder is needed unless outputs go beside the source; ask if the saved one has gone.
        if !useSourceFolder && !(outputFolder.map { SavedChoices.folderExists($0.path) } ?? false) {
            // Forget the missing folder.
            outputFolder = nil
            // Ask for another.
            chooseOutputFolder()
            // Cancelled: queue nothing.
            guard outputFolder != nil else { return [] }
        }
        // The person must agree to any detail that would be lost; Cancel queues nothing.
        guard approveDetailLoss(ready) else { return [] }
        // Ask which picture shape an MKV should state, where needed; Cancel queues nothing.
        guard let shapeChoices = askPictureShapes(ready) else { return [] }
        // The IAMF copies to make, after the person has agreed to any that are not exact; Cancel queues nothing (D-309).
        guard let iamfCopies = askIAMFCopies(ready) else { return [] }
        // The names the list shows, read again from the drive.
        // Plan all names together, reading the drive again so they are current.
        let names = plannedOutputs(runnable, listing: true)
        // The files whose separate IAMF copy was asked for (the in-movie option is separate from it).
        var separateIAMF = Set<URL>()
        // compactMap: files that fail a check return nil and are dropped.
        let jobs: [QueuedRemux] = ready.compactMap { source in
            // Needs facts.
            guard let info = inspections[source] else { return nil }
            // An unusable trim is reported, not ignored.
            if let why = trimBlocker(source) {
                // Tell the person.
                status = "\(source.lastPathComponent) was not queued. \(why)"
                // Log it.
                transcript.append("Could not add \(source.lastPathComponent): \(why)\n")
                // Not queued.
                return nil
            }
            // The options to use, as a copy that this function may adjust.
            var selected = overrides[source] ?? options
            // Audio files and whole-file copies take no video options.
            if selected.isAudio || info.copiesWhole(selected.format) {
                // Video options have no meaning for an audio file, and nothing may be replaced in place.
                // Subtitles off.
                selected.includeSubtitles = false
                // AAC fallback off.
                selected.aac = false
                // Extra ALAC output off.
                selected.addALAC = false
                // Extra FLAC output off.
                selected.addFLAC = false
                // No package.
                selected.package = false
                // Never replace in place.
                selected.overwrite = false
                // No video track renaming.
                selected.renameVideo = false
                // No audio track renaming.
                selected.renameAudio = false
                // No subtitle track renaming.
                selected.renameSubtitles = false
                // Never trash the source.
                selected.trashSourceAfterExport = false
            }
            // A trim applies only to ordinary video outputs.
            let trimmed = !selected.isAudio && !info.copiesWhole(selected.format) && trimRange(source) != nil
            // A trimmed output is a new file.
            if trimmed {
                // A trimmed file is always a new file, and the original is never moved (D-156).
                selected.overwrite = false
                selected.trashSourceAfterExport = false
                selected.package = false
            }
            // A re-encoded file is a new file, and the original is never moved.
            if selected.reencodesSound(for: info) {
                selected.overwrite = false
                selected.trashSourceAfterExport = false
            }
            // A movie with the IAMF sound inside is a new file too (D-309, D-331): the original is never replaced or moved.
            if OptionRules.inMovieApplies(info.optionFacts(trimmed: trimRange(source) != nil), selected.choice()) {
                selected.overwrite = false
                selected.trashSourceAfterExport = false
            }
            // The planned name must exist and be usable.
            guard let output = names[source], output.plan.canUse else {
                // Reasons from the plan, or a general one.
                let why = names[source]?.plan.errors.joined(separator: " ") ?? "Its output name could not be worked out."
                // Tell the person.
                status = "\(source.lastPathComponent) was not queued. \(why)"
                // Log it.
                transcript.append("Could not add \(source.lastPathComponent): \(why)\n")
                // Not queued.
                return nil
            }
            // Use one publication path for an original so replacement and post-export Trash are mutually exclusive.
            // Whether this job replaces the source.
            let replacesOriginal = output.replaces
            // Trash-after-export only when not replacing, so the two are never both applied.
            let trashesSource = selected.trashSourceAfterExport && !replacesOriginal
            // The Stereoscopic choice is checked against the worker's answer for the output format chosen now, so a refused combination is never sent.
            let stereo = StereoChoice.resolve(choice: selected.stereoscopic, info: info.stereo?.value, format: selected.format,
                                              fileName: source.lastPathComponent)
            // A choice that had to go back to Auto is said so in the status line and the Run Log.
            if let note = stereo.fallbackNote { status = note; transcript.append(note + "\n") }
            // No job may move or replace a file another waiting or running job needs, in either direction (D-315).
            if QueueJobRules.clash(new: QueueFiles(inputs: [source], removes: trashesSource || replacesOriginal ? [source] : []),
                                   existing: queuedFiles) != nil {
                // Log it.
                transcript.append("Could not add \(source.lastPathComponent): another job still needs this source.\n")
                // Not queued.
                return nil
            }
            // Where the output goes.
            let folder = output.folder
            // What the file contains.
            let types = info.capabilities
            // A choice that does not apply to this file is not applied; the stored choice is untouched (OptionRules, #388).
            // Switch off options that do not apply to this file; the stored choice is untouched.
            selected = selected.effective(for: info, trimmed: trimmed)
            // Track kinds whose titles are renamed.
            let titles = [(selected.renameVideo, "video"), (selected.renameAudio, "audio"),
                          (selected.renameSubtitles, "subtitle")]
                // Keep the names whose flag is on.
                .compactMap { $0.0 ? $0.1 : nil }
            // Caption standards to extract (608, 708), only when subtitles are kept.
            let cea = selected.includeSubtitles
                ? [(selected.cea608, 608), (selected.cea708, 708)].compactMap { $0.0 ? $0.1 : nil } : []
            // HDR conversions to make; none for audio, whole-file copies, or MKV with caption extraction.
            // Exactly the details the person was shown and agreed to (or the setting agreed to for them).
            // The lost details the person was shown, in the form the worker accepts.
            let shown = LossNotice.agreeable(lossItems(for: source))
            // Tracks whose full Dolby Vision second layer was shown and agreed to; only these get accept_fel_loss (#582).
            let approvedFullLayer = Set(shown.filter { $0.kind == OptionRules.fullLayerKind }.compactMap(\.track))
            let hdr = selected.isAudio || info.copiesWhole(selected.format) || selected.format == "MKV" && !cea.isEmpty ? [] : selected.hdrJobs(for: info, approvedFullLayer: approvedFullLayer)
            // If the saved setting agreed for them, mark them so the log says so.
            let agreed = agreedBySetting.contains(source) ? LossNotice.markedAsAgreedBySetting(shown) : shown
            // The name is fixed now: a later change of the list or of Settings does not rename this job.
            // The final file name, fixed now so later changes do not rename this job.
            let filename = output.plan.name
            // The worker's job description; the names (snake_case) are the keys the Python worker reads, so they must not be renamed.
            let job = RemuxJob(source: source.path, destination: folder.appendingPathComponent(filename).path,
                               subtitles: selected.includeSubtitles, cea_formats: cea,
                               aac: selected.aac,
                               // Lossless companion codecs to make, from what the file contains.
                               lossless_codecs: selected.losslessCodecs(for: types),
                               // Only keep ALAC donor choices that still match a source group and choice found by inspection.
                               alac_sources: (alacOverrides[source] ?? [:]).filter { item in
                                   info.alacSourceGroups?.contains { group in
                                       group.id == item.key && group.choices.contains { $0.id == item.value }
                                   } ?? false
                               },
                               // Audio track changes (titles, ordering) chosen on the sheet.
                               audio_changes: selected.audioChanges, titles: titles, package: selected.package,
                               overwrite: replacesOriginal, trash_source_after_export: trashesSource,
                               // Ids of the lost details the person agreed to (older and newer worker argument forms are both sent).
                               accept_metadata_loss: LossNotice.ids(agreed),
                               accept_losses: agreed,
                               // Speaker layout to fall back on when a channel layout is not known.
                               speaker_fallback: selected.effectiveSpeakerFallback,
                               // Catalog lookup for video, or the music lookup for audio exports (#391).
                               lookup: selected.isAudio ? selected.musicLookup : selected.lookup, trickplay: selected.trickplay, catalog_artwork: selected.catalogArtwork,
                               // Whether a stereo Dolby track is replaced (Settings).
                               replace_stereo_dolby: AudioSettings.replacesStereoDolby,
                               // HDR conversions chosen, then the Auro-3D facts: tracks detected, tracks not examined, and whether the whole file was unexamined.
                               hdr_streams: hdr,
                               audio_reencode: AudioReencode.jobs(selected.reencodes(for: info).tracks,
                                                                  selected.reencodes(for: info).choices),
                               suggest_audio_reencode: AudioReencode.suggests,
                               auro_detected: auroDetected(source).sorted(),
                               auro_unchecked: auroNotChecked(source).sorted(),
                               auro_unexamined: auroUnchecked.contains(source),
                               // Channels to save (nil = all), the picture shape to state, whether to keep the data sidecar, and any edited chapters.
                               programmes: Self.chosenProgrammes(selected, info),
                               pictureShape: shapeChoices[source] ?? PictureShapeChoice.forWorker(
                                   selected.pictureShape ?? PictureShapeChoice.setting(),
                                   shapes: info.pictureShapes?.count ?? 0),
                               dataSidecar: RemuxSettings.keepsDataSidecar,
                               chapters: editedChapters[source],
                               // The trim section, or nil when none; losses agreed travel with it.
                               trim: trimmed ? trimRange(source).map {
                                   TrimJob(start: $0.start, end: $0.end, unit: joinUnit,
                                           method: $0.method.isEmpty ? nil : $0.method,
                                           acceptedLosses: LossNotice.ids(agreed), acceptedLossItems: agreed)
                               } : nil,
                               // The Stereoscopic choice, only when the worker allows it for this output; else Auto.
                               stereoscopic: stereo.send,
                               // The IAMF sound inside the movie, only when ticked, possible and (for a loss) agreed to above.
                               iamfInMovie: iamfMovieOptions(selected: selected, plan: iamfCopies[source]),
                               // This file's choice in the chapter editor, else the setting, fixed now so a stopped job keeps it.
                               chapterPictures: chapterPictureChoice[source] ?? ChapterPictureSettings.automatic)
            // Encode the job as JSON text; failure drops the file.
            guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else {
                // Not queued.
                return nil
            }
            // The job travels as one command-line argument, which macOS limits to about 1 MB for everything. A very long
            // chapter list could not be passed, so it is refused here, in words, instead of failing as the job starts.
            // The job is one command-line argument and macOS limits all arguments to about 1 MB, so very large chapter lists are refused here in plain words.
            if data.count > 900_000 {
                // Tell the person.
                status = "\(source.lastPathComponent) was not queued: its edited chapter list is too large to pass to the remux (the limit is about 900 KB)."
                // Log it with a way out.
                transcript.append(status + " Remove some chapters or use fewer, shorter names, then queue it again.\n")
                // Not queued.
                return nil
            }
            // Another copy of the app may be using the source or the name (D-326).
            if let words = claimRefusal([.init(path: source.path, role: .source, what: "a remux"),
                                         .init(path: folder.appendingPathComponent(filename).path, role: .output, what: "a remux")]) {
                status = words
                transcript.append("Could not add \(source.lastPathComponent): \(words)\n")
                return nil
            }
            // Key under which the name is reserved.
            let destinationKey = OutputNamer.reservationKey(folder: folder, name: filename)
            // Reserve it so no other job takes it.
            reservedDestinations.insert(destinationKey)
            // Remember that the separate IAMF copy was asked for (it follows below).
            if selected.iamf { separateIAMF.insert(source) }
            // The queue entry: the job JSON goes as arguments, and the options are kept so a stop can restore the file.
            return QueuedRemux(source: source, folder: folder,
                               destinationKey: destinationKey, trashesSourceAfterExport: trashesSource,
                               // the row text shown in the queue.
                               settingsSummary: [hdrApplicability(for: source), queueSummary(for: source),
                                                 agreed.isEmpty ? nil : LossNotice.agreedLine(LossNotice.ids(agreed).count)]
                                   .compactMap { $0 }.joined(separator: " · "),
                               arguments: ["--job", json], agreedCount: LossNotice.ids(agreed).count,
                               replacesOriginal: replacesOriginal, inspection: info, override: overrides[source],
                               alacOverride: alacOverrides[source], trimRange: self.trimRange(source), trimUnit: joinUnit, outputName: filename,
                               typedName: customNames[source], chapters: editedChapters[source],
                               chapterPictures: chapterPictureChoice[source])
        }
        // Each IAMF copy goes BEFORE its file's normal job, so it reads the original even when that job replaces or trashes it.
        let withCopies = jobs.flatMap { main -> [QueuedRemux] in
            // No copy asked for, or not agreed to, or no name could be found.
            guard separateIAMF.contains(main.source), let plan = iamfCopies[main.source], let copy = iamfJob(after: main, plan: plan) else { return [main] }
            return [copy, main]
        }
        // The queued files leave the staging list.
        removeSources(Set(jobs.map(\.source)))
        // The new entries.
        return withCopies
    }

    /// The IAMF plan for a file when its options ask for the copy and it can be made, else nil (D-309). Uses the same
    /// rules as the options panel, so a copy is never queued that the panel showed as not available.
    private func iamfPlanWanted(for source: URL) -> IAMFPlan? {
        // Needs facts, and a file chosen to be copied as it is takes no extra outputs.
        guard let info = inspections[source] else { return nil }
        let stored = overrides[source] ?? options
        guard stored.iamf || stored.iamfInMovie, !info.copiesWhole(stored.format) else { return nil }
        // A trim applies only to ordinary video outputs, exactly as when the job is made.
        let trimmed = !stored.isAudio && trimRange(source) != nil
        let facts = info.optionFacts(trimmed: trimmed)
        // Either way of having the sound (a separate file, or inside the movie) needs its own rules to pass.
        let separate = stored.iamf && OptionRules.applicability(of: .iamf, facts: facts, choice: stored.choice()).isEnabled
        let inMovie = stored.iamfInMovie && OptionRules.applicability(of: .iamfInMovie, facts: facts, choice: stored.choice()).isEnabled
        guard separate || inMovie, let plan = facts.iamfPlan, plan.available else { return nil }
        return plan
    }

    /// True when the person asked for IAMF sound for this file and the Eclipsa Audio settings are no longer the ones its plan was
    /// made under (#502). A record made without the settings stamp is never called stale.
    private func iamfSettingsAreStale(for source: URL) -> Bool {
        guard let info = inspections[source], let stamp = info.iamfSettings else { return false }
        let stored = overrides[source] ?? options
        guard stored.iamf || stored.iamfInMovie else { return false }
        return stamp != AudioSettings.iamfEnvironment
    }

    /// The `iamfInMovie` value of a remux job: how the sound is stored and, for a loss the person accepted, `agreed`. Nil when the
    /// file's options do not ask for it or no plan is going ahead (D-309, #345).
    private func iamfMovieOptions(selected: QueueOptions, plan: IAMFPlan?) -> IAMFJobOptions? {
        guard selected.iamfInMovie, let plan = plan else { return nil }
        return IAMFJobOptions(coding: AudioSettings.iamfCoding, lossy: "opus", approximate: AudioSettings.iamfApproximateAllowed,
                              track: plan.track, agreed: plan.needsAgreement ? true : nil)
    }

    /// Works out which files get an IAMF copy and asks about the ones that are not exact (D-309, D-082 pattern). Output: the
    /// plan for each file whose copy goes ahead, or nil when the person cancelled (nothing is queued). "Skip" leaves out only
    /// the copies that are not exact; the normal outputs and the exact copies are still queued.
    private func askIAMFCopies(_ files: [URL]) -> [URL: IAMFPlan]? {
        // Every file that asks for a copy it can have.
        var wanted: [URL: IAMFPlan] = [:]
        for source in files { if let plan = iamfPlanWanted(for: source) { wanted[source] = plan } }
        // Those that lose something need the person's agreement first.
        let needing = files.compactMap { source in wanted[source].flatMap { $0.needsAgreement ? (source, $0) : nil } }
        guard !needing.isEmpty else { return wanted }
        // The same plain-words notice for one file or several.
        let message = IAMFNotice.message(needing.map { (name: $0.0.lastPathComponent, plan: $0.1) })
        switch LossDialog.askIAMF(title: IAMFNotice.title, message: message) {
        case .cancel:
            return nil
        case .skip:
            for (source, _) in needing { wanted[source] = nil }
            transcript.append("IAMF: the copy was skipped for \(needing.count == 1 ? "1 file" : "\(needing.count) files") because it is not an exact copy and was not agreed to.\n")
            return wanted
        case .make:
            return wanted
        }
    }

    /// The queue entry for one file's IAMF copy, or nil when no free name could be found. Its name is the main output's name
    /// with _IAMF added, kept free of every other file and queued name. The copy is its own worker job (D-309).
    private func iamfJob(after main: QueuedRemux, plan: IAMFPlan) -> QueuedRemux? {
        // The first free <name>_IAMF.mp4 beside the main output.
        let taken = takenNames(in: main.folder, reserved: reservedDestinations, listing: true)
        guard let stem = OutputNamer.nextFree(IAMFCopy.stem(forOutput: main.outputName), extension: IAMFCopy.fileExtension, taken: taken) else {
            transcript.append("IAMF: no free name was found for the copy of \(main.name), so it was not queued.\n")
            return nil
        }
        let filename = "\(stem).\(IAMFCopy.fileExtension)"
        // The name must pass the same rules as any output name (length, forbidden characters).
        let problems = OutputNameRules.problems(filename, folder: main.folder.path)
        guard problems.errors.isEmpty else {
            transcript.append("IAMF: the copy of \(main.name) was not queued. \(problems.errors.joined(separator: " "))\n")
            return nil
        }
        // `agreed` is set only for a copy the person accepted above; an exact copy is only stated.
        let job = IAMFJob(source: main.source.path, destination: main.folder.appendingPathComponent(filename).path,
                          iamf: IAMFJobOptions(coding: AudioSettings.iamfCoding, lossy: "opus",
                                               approximate: AudioSettings.iamfApproximateAllowed, track: plan.track,
                                               agreed: plan.needsAgreement ? true : nil))
        guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else { return nil }
        if let words = claimRefusal([.init(path: main.folder.appendingPathComponent(filename).path, role: .output,
                                           what: "an IAMF copy")]) {
            transcript.append("IAMF: the copy of \(main.name) was not queued. \(words)\n")
            return nil
        }
        // Reserve the name so no other job takes it.
        let key = OutputNamer.reservationKey(folder: main.folder, name: filename)
        reservedDestinations.insert(key)
        // The queue entry. It never trashes or replaces anything, and there is no list entry to restore if it is stopped.
        return QueuedRemux(source: main.source, folder: main.folder, destinationKey: key, trashesSourceAfterExport: false,
                           settingsSummary: IAMFNotice.rowLine(plan), arguments: ["--job", json], outputName: filename,
                           jobKind: .iamfCopy)
    }

    /// Queue every staged source that passed inspection and compatibility checks.
    /// Used by the Add to Queue button.
    func addToQueue() {
        // All runnable files.
        appendToQueue(runnable)
    }

    /// Queue one staged source after confirming it is ready.
    /// Used by a row's own button.
    func addFileToQueue(_ source: URL) {
        // Only if it is runnable.
        guard runnable.contains(source) else { return }
        // Just this file.
        appendToQueue([source])
    }

    /// Append prepared jobs and update progress when a queue is already running.
    /// Adds to the waiting jobs; if a queue already runs, its progress maths is updated.
    private func appendToQueue(_ ready: [URL]) {
        // Build the queue entries (may ask questions).
        // A job that saves to the Time Machine drive asks about a running backup now, and keeps the answer (D-342).
        let before = status
        // The jobs made.
        let jobs = prepareJobs(ready)
        // A file that was refused leaves its reason in the status line; keep it instead of overwriting it with "Queue ready." below.
        let refusal = status != before && status.contains(" was not queued") ? status : nil
        // Cancelled or nothing ready.
        guard !jobs.isEmpty else { return }
        // Add to the end.
        pendingJobs.append(contentsOf: jobs)
        // The Time Machine look-up and question follow, away from the window (#542).
        askTimeMachineSoon(for: jobs)
        // A queue run is under way.
        if running {
            // Log it.
            transcript.append("Added \(jobs.count) \(jobs.count == 1 ? "job" : "jobs") to the queue.\n")
            // Recalculate the bar for the longer queue.
            updateQueueProgress()
        } else {
            // Idle: reset the bar.
            progressValue = 0
            // Say so, and keep a refused file's reason beside it.
            status = refusal.map { "Queue ready. \($0)" } ?? "Queue ready."
        }
    }

    /// Refresh the visual progress, Dock badge and current job label.
    /// The percentage is the same in both tabs (#404).
    private func updateQueueProgress() {
        // Only during a queue run.
        guard let progress = queueProgress else { return }
        // Number of waiting jobs that count.
        let waiting = progress.includesWaitingJobs ? pendingJobs.count : 0
        // One rule for the bar in both tabs: finished jobs fully, the running job by its own progress (#404).
        // Combine finished jobs (full), the running job (its own fraction) and waiting jobs, by file size.
        progressValue = QueueProgressMath.fraction(
            // sizes in bytes.
            finished: progress.finishedSizes, running: activeJob.map(jobSize),
            // the running job's own progress.
            runningFraction: progress.currentFraction,
            // sizes of waiting jobs.
            waiting: progress.includesWaitingJobs ? pendingJobs.map(jobSize) : [])
        // Show the percentage on the Dock icon (formatted as a whole-number percent).
        NSApplication.shared.dockTile.badgeLabel = progressValue.formatted(.percent.precision(.fractionLength(0)))
        // Show the same progress as a Live Activity in the menu bar, when that is switched on and the Mac supports it (D-440).
        // Only while a job is running: between jobs the bar counts the job that just ended (a failed one as fully done) and has no
        // job name, and neither belongs on the card (#599).
        if let job = activeJob { LiveActivityBridge.shared.update(name: job.name, fraction: progressValue, waiting: waiting) }
        // Do not overwrite the "Stopping" text.
        if let job = activeJob, !stopping {
            // "n of m · name" for a queue, or a simple line.
            status = progress.includesWaitingJobs
                // Queue form.
                ? "\(progress.completed + 1) of \(progress.completed + 1 + waiting) · \(job.name)"
                // Single form.
                : job.jobKind == .join ? "Joining clips…" : "\(job.jobKind.runningWords) \(job.name)"
        }
    }

    /// Locate the bundled worker or report the packaging error.
    /// Returns nil after recording an error when the script is missing; the caller must stop.
    private func jobEngine() -> URL? {
        // The worker script must exist.
        guard let script = engine else {
            // Tell the person.
            status = "The app bundle is missing its remux engine."
            // Log it.
            transcript.append(WorkerDiagnostics.record("Starting jobs", reason: status) + "\n")
            // Caller stops.
            return nil
        }
        // The worker script's location.
        return script
    }

    /// Reuse a successful dependency check for later jobs in this session.
    /// Runs the worker's `--setup-tools` once per session and remembers success. Returns false when setup failed.
    private func checkTools(_ script: URL) async -> Bool {
        // Already done.
        if toolsChecked { return true }
        // Run the tool setup (it may install or verify ffmpeg and others).
        let success = await run(script, arguments: ["--setup-tools"], name: "Tool setup") { _ in }
        // Remember only success, so a failure is retried.
        toolsChecked = success
        // Result.
        return success
    }

    /// Run dependency setup explicitly without beginning a remux.
    /// The Check Tools button: runs the check alone.
    func setupTools() {
        // Only when idle and the worker exists.
        guard !running, !inspecting, let script = jobEngine() else { return }
        // Shows the busy state.
        inspecting = true
        // Force a fresh check.
        toolsChecked = false
        // Message.
        status = "Checking media tools…"
        // Run asynchronously.
        Task {
            // Do the check.
            let success = await checkTools(script)
            // Idle.
            inspecting = false
            // Result message.
            status = success ? "Media tool check complete." : "Tool setup did not complete. See the Run Log."
        }
    }

    /// Select an ordered group of clips through the native file picker.
    /// Add Clips button on the Joining tab.
    func addJoinClips() {
        // Not mid-join or mid-drop.
        guard !joinTabLocked, !loadingDrop else { return }
        // Choose files of the joinable kinds and add them.
        appendJoinClips(selectMedia(multiple: true, types: MediaTypes.joinTypes))
    }

    /// Append supported clips in received order while ignoring duplicates.
    /// The same file may be added more than once (to use several sections of it); only unsupported types are dropped.
    private func appendJoinClips(_ clips: [URL]) {
        // A file may be added more than once, to use several of its sections.
        // Keep joinable types and wrap each in a JoinClip with its own identity.
        let added = clips.filter { isSupportedMedia($0, MediaTypes.joinTypes) }.map { JoinClip(url: $0) }
        // Add to the list.
        joinList.append(contentsOf: added)
        // Select the first clip if none is selected.
        if joinSelection == nil { joinSelection = joinList.first?.id }
        // Read which Auro-3D tracks each clip has.
        readAuroTracks(added.map(\.url))
        // Start detecting Auro-3D in them.
        detectAuro(added.map(\.url))
        // Several clips give no single file to show.
        // A single clip is also offered to Properties and Metadata; several give no single file to show.
        if !added.isEmpty && joinList.count == 1 { offerToFileTabs(joinList[0].url) }
    }

    /// Why the list cannot be joined yet: the same file twice in a row.
    /// Joining the same file twice in a row would repeat content without a break, so it is refused until another clip sits between.
    var joinOrderProblem: String? {
        // Walk neighbouring pairs; enumerated() gives the position of each pair.
        for (position, pair) in zip(joinList, joinList.dropFirst()).enumerated()
        // Same file (standardized) in both.
        where pair.0.url.standardizedFileURL == pair.1.url.standardizedFileURL {
            // Message with the 1-based positions.
            return "Clips \(position + 1) and \(position + 2) are the same file next to each other. "
                // the way out.
                + "Move another clip between them, or remove one."
        }
        // No problem found.
        return nil
    }

    /// List a clip's file again at the end, with its own start and end still to choose.
    /// Gives the new clip its own start and end (a new identity) but copies the Auro-3D facts.
    fileprivate func repeatJoinClip(_ id: UUID) {
        // Not mid-join; the clip must exist.
        guard !joinTabLocked, let clip = joinList.first(where: { $0.id == id }) else { return }
        // New clip for the same file.
        let copy = JoinClip(url: clip.url)
        // At the end.
        joinList.append(copy)
        // Copy the Auro-3D facts.
        joinAuro[copy.id] = joinAuro[id]
        // Select it.
        joinSelection = copy.id
    }

    /// Keep the selected clip’s destination index inside the join list.
    /// - Parameter offset: -1 for up, +1 for down. True when the selected clip has a place to go.
    func canMoveJoinClip(by offset: Int) -> Bool {
        // Position of the selected clip.
        guard let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return false }
        // The target position must be inside the list.
        return joinList.indices.contains(index + offset)
    }

    /// Move the selected clip without changing its identity.
    /// Swaps the selected clip with its neighbour.
    func moveJoinClip(by offset: Int) {
        // Only if the move is possible.
        guard canMoveJoinClip(by: offset),
              let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return }
        // Swap in place; the clip keeps its identity so ranges and Auro facts follow it.
        joinList.swapAt(index, index + offset)
    }

    /// Remove the selected clip and update the list selection.
    /// Also forgets the clip's own range and Auro facts.
    func removeJoinClip() {
        // Position of the selected clip.
        guard let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return }
        // Take it out.
        let removed = joinList.remove(at: index)
        // If no other clip uses the file, withdraw it from the other tabs' hand-offs.
        if !joinSources.contains(removed.url) { withdraw([removed.url]) }
        // Stop Auro-3D checks for it.
        releaseAuroChecks([removed.url])
        // Forget its start and end.
        joinRanges[removed.id] = nil
        // Forget its Auro-3D facts.
        joinAuro[removed.id] = nil
        // Select the neighbour, or nothing when the list is empty.
        joinSelection = joinList.isEmpty ? nil : joinList[min(index, joinList.count - 1)].id
    }

    /// Empty the join list. Files already joined are not touched.
    /// Does nothing while a join runs. The joined file already saved is not touched.
    func clearJoinClips() {
        // The list is locked during a join.
        guard !joinTabLocked else { return }
        // Remember the files so their related state can be released.
        let removed = Set(joinSources)
        // Remove them from the other tabs' waiting hand-offs.
        withdraw(removed)
        // Empty the list.
        joinList = []
        // Forget every clip's start and end.
        joinRanges = [:]
        // Forget the Auro-3D track choices.
        joinAuro = [:]
        // Nothing selected.
        joinSelection = nil
        // Stop Auro-3D checks for the removed files.
        releaseAuroChecks(removed)
    }

    /// Read which tracks of these files can be treated as Auro-3D.
    /// Asks the worker which tracks of each file could be Auro-3D (the result fills joinAuroTracks; files that could not be read go to joinAuroUnread so the screen can say so).
    fileprivate func readAuroTracks(_ files: [URL]) {
        // Nothing to read, or no worker.
        guard !files.isEmpty, let script = engine else { return }
        // Forget old answers before asking again.
        for file in files {
            // Clear the track list.
            joinAuroTracks[file] = nil
            // Clear the unread flag.
            joinAuroUnread.remove(file)
            // Clear the badge.
            joinWebOptimised[file] = nil
        }
        // Read in the background, one file after another.
        Task {
            // Each file in turn.
            for file in files {
                // The web-optimised badge reads box headers only, so it is quick; no badge when it does not apply.
                joinWebOptimised[file] = await WebOptimisedBadge.read(file, script: script)
                // Ask the worker; nil means it could not read the file.
                if let tracks = await AuroTrack.read(file, script: script) {
                    // Keep the tracks.
                    joinAuroTracks[file] = tracks
                // Could not be read.
                } else {
                    // Remember that.
                    joinAuroUnread.insert(file)
                }
            }
        }
    }

    /// Choose, or stop choosing, one track of a clip to be treated as Auro-3D.
    /// - Parameters: chosen whether the track is now treated as Auro-3D; track which one; clip the clip's identity. The choice is per clip, keyed by track index, with the label kept to detect later changes (see auroChoiceProblem).
    fileprivate func setAuro(_ chosen: Bool, track: AuroTrack, clip: UUID) {
        // No changes during a join.
        guard !joinTabLocked else { return }
        // The clip's current choices (index to label).
        var tracks = joinAuro[clip] ?? [:]
        // Setting a dictionary value to nil removes the key.
        tracks[track.index] = chosen ? track.label : nil
        // Store nothing when no track is chosen.
        joinAuro[clip] = tracks.isEmpty ? nil : tracks
    }

    /// Examine the sound of these files for Auro-3D, one at a time, unless already done or waiting.
    /// Adds files to a waiting list and starts the examiner. A file is skipped when it was examined, is being examined or is already waiting, so repeated calls are cheap.
    fileprivate func detectAuro(_ files: [URL]) {
        // Filter with a where-clause.
        for file in files where auroDetection[file] == nil && auroExamining != file && !auroPending.contains(file) {
            // Put it at the end of the waiting list.
            auroPending.append(file)
        }
        // Start the examiner if it is idle.
        examineNextForAuro()
    }

    /// Examine these files again, after a check that gave no result.
    /// Used when an earlier check gave no result, to try once more.
    fileprivate func detectAuroAgain(_ file: URL) {
        // Already being examined or waiting.
        guard auroExamining != file, !auroPending.contains(file) else { return }
        // What is known stays until the new result arrives, so that a job started meanwhile is no less careful.
        // Wait for its turn.
        auroPending.append(file)
        // Start the examiner if it is idle.
        examineNextForAuro()
    }

    /// One examiner at a time: takes the next waiting file, runs the worker that examines its sound, and stores the per-track result ("detected", "not checked"...). It calls itself when finished, so the whole waiting list is worked through. A file that cannot be examined is marked unchecked, never silently treated as free of Auro-3D.
    private func examineNextForAuro() {
        // Only when idle, with the worker present and something waiting.
        guard auroWorker == nil, let script = engine, !auroPending.isEmpty else { return }
        // Take the next file.
        let file = auroPending.removeFirst()
        // Build the process and its output pipe (not yet started).
        let (worker, pipe) = AuroState.worker(file, script: script)
        // Starting may fail.
        do {
            // Started here, so that a worker which can be asked to end is always running.
            // Start now so that a running worker exists whenever auroWorker is set; it can then be ended on request.
            try worker.run()
        // Could not start.
        } catch {
            // Mark as unchecked unless an earlier result exists.
            if auroDetection[file] == nil { auroUnchecked.insert(file) }
            // Move on to the next file (a return of the recursive call, which returns Void).
            return examineNextForAuro()
        }
        // Close our write end so reading ends with the process.
        try? pipe.fileHandleForWriting.close()
        // Remember the running worker.
        auroWorker = worker
        // Remember which file it examines.
        auroExamining = file
        // Wait for the result without blocking.
        Task {
            // Per-track states, or nil on failure.
            let states = await AuroState.results(worker, pipe)
            // A worker that was ended because its file was removed reports nothing.
            // Identity check (===): if the worker was replaced because its file was removed, ignore its output.
            guard auroWorker === worker else { return }
            // Examiner idle.
            auroWorker = nil
            // No file being examined.
            auroExamining = nil
            // A result arrived.
            if var states {
                // A track once detected stays detected.
                // A track found earlier stays detected even if this run was less sure.
                for track in auroDetected(file) { states[track] = "detected" }
                // Store the result.
                auroDetection[file] = states
                // It has been checked now.
                auroUnchecked.remove(file)
            // No result and no earlier one.
            } else if auroDetection[file] == nil {
                // Mark as unchecked.
                auroUnchecked.insert(file)
            }
            // Go on with the next waiting file.
            examineNextForAuro()
        }
    }

    /// Stop examining files that are in neither list any more, and forget what was found in them.
    /// - Parameter removed: files just taken out of a list. Only files that are in neither the join list nor the Remux list are forgotten.
    private func releaseAuroChecks(_ removed: Set<URL>) {
        // Files no longer used anywhere.
        let gone = removed.subtracting(joinSources).subtracting(sources)
        // Stop waiting for them.
        auroPending.removeAll { gone.contains($0) }
        // Forget what was found.
        for file in gone {
            // Result.
            auroDetection[file] = nil
            // Unchecked flag.
            auroUnchecked.remove(file)
        }
        // One of them is being examined now.
        if let file = auroExamining, gone.contains(file) {
            // End its process if still running.
            if auroWorker?.isRunning == true { auroWorker?.terminate() }
            // Examiner idle.
            auroWorker = nil
            // No file.
            auroExamining = nil
        }
        // Continue with whatever still waits.
        examineNextForAuro()
    }

    /// End an unfinished Auro-3D check as the app closes.
    // Called when the app quits, so no worker is left running.
    fileprivate func stopAuroChecks() {
        // Nothing more will start.
        auroPending = []
        // End the running worker.
        if auroWorker?.isRunning == true { auroWorker?.terminate() }
    }

    /// The track indexes found to be Auro-3D in a file (result state "detected").
    fileprivate func auroDetected(_ file: URL) -> Set<Int> {
        // filter keeps the dictionary entries whose state is "detected"; .keys takes their indexes.
        Set((auroDetection[file] ?? [:]).filter { $0.value == "detected" }.keys)
    }

    /// The track indexes whose sound could not be examined (state "not checked").
    fileprivate func auroNotChecked(_ file: URL) -> Set<Int> {
        // Same pattern for "not checked".
        Set((auroDetection[file] ?? [:]).filter { $0.value == "not checked" }.keys)
    }

    /// What is still unknown about a file's sound, or nil when every track that could carry Auro-3D was examined.
    /// protects is the setting for tracks that cannot be checked; protected lists tracks protected anyway.
    // Wording changes between "being examined", "waiting", whole-file unchecked, and individual tracks unchecked; the final words say whether such tracks are protected from being changed (setting).
    fileprivate func auroCheckNote(_ file: URL, protects: Bool, protected: Set<Int> = []) -> String? {
        // The examiner is working on this file now.
        if auroExamining == file { return "Examining the sound for Auro-3D…" }
        // Waiting its turn.
        if auroPending.contains(file) { return "Auro-3D not checked yet" }
        // Suffix saying what the setting does with unchecked tracks.
        let effect = protects ? " (protected)" : " (not protected)"
        // The whole file could not be checked.
        if auroUnchecked.contains(file) { return "Auro-3D not checked" + effect }
        // Tracks not checked, minus those protected for another reason, in order.
        let tracks = auroNotChecked(file).subtracting(protected).sorted()
        // Nothing to say if all were checked.
        return tracks.isEmpty ? nil
            // Track numbers are shown 1-based (index + 1).
            : "Auro-3D not checked: " + tracks.map { "track \($0 + 1)" }.joined(separator: ", ") + effect
    }

    /// The line under a Remuxing file about Auro-3D, or nil when there is nothing to say.
    // Combines "detected" and "not checked" phrases; nil when neither applies.
    fileprivate func remuxAuroNote(_ source: URL, protects: Bool) -> String? {
        // 1-based names of detected tracks.
        let detected = auroDetected(source).sorted().map { "track \($0 + 1)" }
        // Up to two phrases; compactMap drops the nils.
        let parts = [detected.isEmpty ? nil : "Auro-3D detected: " + detected.joined(separator: ", "),
                     // (second phrase) what is unknown.
                     auroCheckNote(source, protects: protects)].compactMap { $0 }
        // Join the phrases with a middle dot.
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// The tracks of a clip protected as Auro-3D without the user's choice or because of it.
    // Returns three sets of track indexes: detected by examination, treated as Auro-3D because the track's name says so, and chosen by the person.
    private func auroProtected(_ clip: JoinClip) -> (detected: Set<Int>, named: Set<Int>, chosen: Set<Int>) {
        // Detected, named (tracks flagged by their name), and chosen.
        (auroDetected(clip.url), Set((joinAuroTracks[clip.url] ?? []).filter(\.named).map(\.index)),
         Set((joinAuro[clip.id] ?? [:]).keys))
    }

    /// The line under a clip that says which of its tracks are treated as Auro-3D.
    // Explains each protected track and why (detected, from its name, or the person's choice).
    fileprivate func auroNote(_ clip: JoinClip) -> String? {
        // Tuple destructuring.
        let (detected, named, chosen) = auroProtected(clip)
        // All protected tracks, sorted, each with its reason in brackets.
        let parts = detected.union(named).union(chosen).sorted().map {
            // One phrase; the nested ternary chooses the reason.
            "track \($0 + 1) (\(detected.contains($0) ? "detected" : named.contains($0) ? "from its name" : "your choice"))"
        }
        // nil when none are protected.
        return parts.isEmpty ? nil : "Treated as Auro-3D: " + parts.joined(separator: ", ")
    }

    /// The line under a clip about tracks whose sound has not been examined.
    // Overload for clips: tracks protected by name or choice are excluded from the "not checked" list.
    fileprivate func auroCheckNote(_ clip: JoinClip, protects: Bool) -> String? {
        // Only the named and chosen sets are needed.
        let (_, named, chosen) = auroProtected(clip)
        // Delegate to the file-level note.
        return auroCheckNote(clip.url, protects: protects, protected: named.union(chosen))
    }

    /// Check that every chosen track is still the track that was chosen, since a file can change after it is
    /// listed. Returns why the join cannot go on, or nil.
    /// Returns a message when a chosen track no longer exists with the same label (the file changed since it was listed), else nil. A changed choice is cleared so the join cannot use a wrong track.
    private func auroChoiceProblem(_ clips: [JoinClip], chosen picked: [UUID: [Int: String]], script: URL) async -> String? {
        // Each clip.
        for clip in clips {
            // Skip clips with no choice.
            guard let chosen = picked[clip.id] else { continue }
            // Read the file's tracks again.
            guard let tracks = await AuroTrack.read(clip.url, script: script) else {
                // Cannot verify: refuse.
                return "The Auro-3D choice for \(clip.url.lastPathComponent) could not be checked, because its "
                    // (continuation of the message).
                    + "tracks could not be read."
            }
            // Refresh the stored track list.
            joinAuroTracks[clip.url] = tracks
            // A chosen index with no matching track and label.
            if chosen.contains(where: { index, label in !tracks.contains { $0.index == index && $0.label == label } }) {
                // Clear the stale choice.
                joinAuro[clip.id] = nil
                // Ask the person to choose again.
                return "The tracks of \(clip.url.lastPathComponent) have changed. Right-click the clip and choose "
                    // (continuation of the message).
                    + "its Auro-3D tracks again."
            }
        }
        // All choices still valid.
        return nil
    }

    /// Clears the waiting Properties and Metadata hand-offs for files that were removed, so a tab does not open a file no longer listed.
    private func withdraw(_ removed: Set<URL>) {
        // Waiting for Properties.
        if let source = pendingProperties, removed.contains(source) { pendingProperties = nil }
        // Waiting for Metadata.
        if let source = pendingMetadata, removed.contains(source) { pendingMetadata = nil }
    }

    /// Stage the verified joined output as a new Remuxing input.
    // Used by the "Use joined file" button after a join.
    func useJoinedFile() {
        // Needs a finished joined file and no inspection running.
        guard !inspecting, let joinedFile else { return }
        // Switch to the Remux tab.
        tab = .remuxing
        // Add and inspect it.
        enqueue([joinedFile])
    }

    /// The folder the save dialog opens in.
    // The chosen folder if it still exists; otherwise the folder of the first clip; nil when the list is empty.
    var joinSaveFolder: URL? {
        // The saved choice still exists.
        if let folder = joinFolder, SavedChoices.folderExists(folder.path) { return folder }
        // Fall back to the first clip's folder.
        return joinSources.first?.deletingLastPathComponent()
    }

    /// Opens a folder chooser for the joined file; cancelling leaves the folder as it was.
    func chooseJoinFolder() {
        // Locked during a join.
        guard !joinTabLocked else { return }
        // Folder chooser.
        let picker = NSOpenPanel()
        // Title.
        picker.title = "Choose where to save joined files"
        // Folders only.
        picker.canChooseDirectories = true
        // No files.
        picker.canChooseFiles = false
        // Allow a new folder.
        picker.canCreateDirectories = true
        // Start at the current save folder.
        picker.directoryURL = joinSaveFolder
        // Cancel returns.
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        // Use it.
        joinFolder = folder
    }

    /// The name the join will be saved under, and what stands in its way. `listing` reads the whole folder, as the
    /// start of a join does, so that a drive that tells capitals apart is covered too.
    // Returns nil when the list is empty or there is no folder.
    fileprivate func plannedJoin(listing: Bool = false) -> PlannedOutput? {
        // The default name comes from the first clip; a folder is needed.
        guard let first = joinSources.first, let folder = joinSaveFolder else { return nil }
        // Extension of the joined format.
        let ext = joinFormat
        // Names in use in the folder and reserved by queue jobs.
        let taken = takenNames(in: folder, reserved: reservedDestinations, listing: listing)
        // Stricter rules on FAT drives.
        let fat = OutputNameRules.isFAT(folder.path)
        // The name from the join naming pattern.
        let standard = OutputNamer.defaultPlan(
            // Pattern for joins.
            pattern: OutputWorkflow.join.pattern(in: UserDefaults.standard),
            // The first clip's name without extension.
            source: first.deletingPathExtension().lastPathComponent, extension: ext, folder: folder.path, fat: fat,
            taken: taken)
        // A typed name wins over the default.
        let plan = joinTypedName.map {
            // Check the typed name.
            OutputNamer.typedPlan($0, extension: ext, folder: folder.path, fat: fat, taken: taken)
        // No typed name.
        } ?? standard
        // Bundle the folder, extension, default name stem and name plan into one value for the Save-to row.
        // `split(...).stem` strips the extension from the standard name so the field can show the stem alone;
        // `replaces: false` because a join never overwrites an existing file (the namer has already avoided clashes).
        return PlannedOutput(folder: folder, fileExtension: ext, defaultStem: OutputNameRules.split(standard.name).stem,
                             plan: plan, replaces: false)
    }

    /// Read-only computed property: re-plans the name on each read and treats "no folder or no clips" (nil) as unusable.
    /// Whether the name shown for the join can be used.
    var joinNameUsable: Bool { plannedJoin()?.plan.canUse ?? false }

    /// Starts a join. Inputs: the clip list, per-clip trims, the chosen format and name. Outputs: sets status and
    /// progress, writes the joined file only after every check and approval has passed, and always resets the busy flags.
    /// Side effects: runs the Python worker twice or more (--join-check, then --join), reserves the output name so a
    /// queued job cannot take it, and may show several modal dialogs. Nothing is written if any step is cancelled.
    /// Run the verified joining worker, saving under the name shown beside Save to.
    func joinClips() {
        // Every check and question is in `checkJoin`; only a join that passed all of them is run.
        checkJoin { script, job in
            // The name moves from the join reservation to the job's own, which the run releases when it ends.
            self.reservedDestinations.insert(job.destinationKey)
            self.joinReservation = nil
            // Run alone: the same runner as every other job, keeping what the check wrote in the Run Log.
            self.startRun(script, alone: [job], keepingLog: true)
        }
    }

    /// "Add to Queue" on the Joining tab (D-313, D-315). It asks exactly what "Join Clips" asks, keeps the answers in a
    /// queued job with its name reserved, and clears the tab for the next join. A cancel queues nothing.
    func addJoinToQueue() {
        // While a queue runs the check goes to its own process (D-315 point 7), so the running job is not disturbed.
        guard canChangeWaitingJobs, !joinChecking else { return }
        // Said before any question: a waiting job would take one of these clips away.
        if let file = QueueJobRules.clash(new: QueueFiles(inputs: joinSources), existing: queuedFiles) {
            tellAboutQueueAdd(QueueJobRules.clashMessage(file))
            return
        }
        checkJoin(besideQueue: true) { _, job in self.keepJoinForQueue(job) }
    }

    /// Takes a checked join into the waiting list and lets go of the tab.
    private func keepJoinForQueue(_ job: QueuedRemux) {
        // The check is over. One made beside a running queue never set the busy flags, so it must not clear them.
        let beside = joinChecking
        joinReservation = nil
        if beside {
            joinChecking = false
        } else {
            joiningName = nil
            clearStop()
            joining = false
            running = false
        }
        // Looked at again: a job may have been added while the questions were open.
        if let file = QueueJobRules.clash(new: job.files, existing: queuedFiles) {
            tellAboutQueueAdd(QueueJobRules.clashMessage(file), beside: beside)
            return
        }
        if let words = claimRefusal(claimWants(job)) {
            tellAboutQueueAdd(words, beside: beside)
            return
        }
        reservedDestinations.insert(job.destinationKey)
        // A join that saves to the Time Machine drive asks about a running backup now (D-342).
        pendingJobs.append(job)
        askTimeMachineSoon(for: [job])
        // Clips, sections, Auro-3D ticks and the typed name go; format, folder, unit and lookup are settings and stay.
        clearJoinClips()
        joinInformation = []
        // A queue is still running: its own line and bar count the longer queue; the job's Run Log is left alone.
        if beside && queueRunning {
            updateQueueProgress()
        } else {
            progressValue = 0
            status = "\(job.outputName) was added to the queue."
        }
    }

    /// Says why something could not be added to the queue. While a queue runs the status line belongs to the running job,
    /// so the sentence is shown in a window instead.
    private func tellAboutQueueAdd(_ words: String, beside: Bool? = nil, detail: [String] = []) {
        if beside ?? queueRunning {
            let alert = NSAlert()
            alert.messageText = words
            alert.informativeText = detail.joined(separator: "\n")
            alert.addButton(withTitle: "OK")
            alert.runModal()
        } else {
            status = words
        }
    }

    /// The one way into a join: every check, the `--join-check` dry run and every join question. Nothing else may ask
    /// them or start a join, so no way of starting one can skip a protection. `proceed` is called only when everything
    /// passed, with a job holding the frozen options; the output name is still reserved and the busy flags are still set,
    /// and `proceed` must deal with both. On a cancel or a failure `stopJoin` lets them go here and `proceed` is not called.
    private func checkJoin(besideQueue: Bool = false,
                           then proceed: @escaping @MainActor (_ script: URL, _ job: QueuedRemux) -> Void) {
        // "Add to Queue" while a queue runs (D-315 point 7): the same check, in its own process, leaving the busy flags,
        // the Stop request, the progress and the running job's Run Log alone. Only a queue can run beside it; a join
        // that runs from its tab cannot.
        let beside = besideQueue && queueRunning && !joining
        // Refuse to start while another job runs, while clips are still being inspected, with no clips, or with a
        // bad order; also need a usable plan (listing: true reads the whole folder so case-insensitive drives are covered).
        guard !joinChecking, beside || !running, !inspecting, !joinList.isEmpty, joinOrderProblem == nil,
              let planned = plannedJoin(listing: true)
        else { return }
        // A name that clashes or is invalid: tell the user why and stop before any work.
        guard planned.plan.canUse else {
            // Show the plan's own error texts after a fixed lead-in so the user knows what to change.
            tellAboutQueueAdd("Choose another file name. " + planned.plan.errors.joined(separator: " "), beside: beside)
            // Leave the function; nothing has been reserved yet.
            return
        }
        // Another copy of the app may be using a clip or the name (D-326).
        let wants = joinList.map { FileClaims.Want(path: $0.url.path, role: .source, what: "a join") }
            + [.init(path: planned.folder.appendingPathComponent(planned.plan.name).path, role: .output, what: "a join")]
        if let words = claimRefusal(wants) {
            tellAboutQueueAdd(words, beside: beside)
            return
        }
        // Locate the Python worker script; jobEngine() reports its own failure to the user, so just stop on nil.
        guard let script = jobEngine() else { return }
        // Capture the chosen container ("mkv", "mp4", ...) now because the user could change it while the join runs.
        let format = joinFormat
        // Full destination path: the chosen folder plus the planned (collision-free) file name.
        let output = planned.folder.appendingPathComponent(planned.plan.name)
        // Hold the name so no queued job can claim the same output while this join runs.
        // No queued job can take the name while the join runs.
        // Remember the reservation key so it can be released on every exit path.
        joinReservation = OutputNamer.reservationKey(folder: planned.folder, name: planned.plan.name)
        // Name shown in the progress area while the join runs (a check beside a queue shows none).
        if !beside { joiningName = planned.plan.name }
        // Snapshot the clip list; later edits to the list must not affect this run.
        let clips = joinList
        // Snapshot of everything else the tab holds, for the job.
        let ranges = joinRanges
        let unit = joinUnit
        let auro = joinAuro
        let chosenFolder = joinFolder
        let typedName = joinTypedName
        // Plain source file paths in order; the worker takes them as strings, not URLs.
        let sources = clips.map(\.url)
        // Build one trim dictionary per clip (start, end, unit and optional method) in the same order as the sources.
        let trims = clips.map { clip -> [String: String] in
            // A clip with no stored range gets an empty ClipRange, meaning "use the whole clip".
            let range = joinRanges[clip.id] ?? ClipRange()
            // Start and end are text the user typed; the worker interprets them using `unit` (time or frames).
            var trim = ["start": range.start, "end": range.end, "unit": joinUnit]
            // Only send a method (exact or keyframe) when the user chose one; otherwise the worker decides.
            if !range.method.isEmpty { trim["method"] = range.method }
            // Return the finished trim for this clip.
            return trim
        }
        // The JSON options handed to the worker. Besides sources, destination and trims it carries the per-format
        // exact-start settings and the Auro-3D bookkeeping (what the user ticked, what was detected, what could not
        // be checked, what was never examined) so the worker never treats an Auro-3D track as less protected.
        var options: [String: Any] = ["sources": sources.map(\.path), "destination": output.path, "trims": trims,
                                      // The Setting "When joined audio must be converted, pre-select", so the Run Log can show it (D-514).
                                      "audioPreselect": JoinAudioChoice.setting(stored: UserDefaults.standard.string(forKey: JoinAudioChoice.key)),
                                      // Make a picture for each chapter without one when the output is an MP4 or MOV (D-370, Settings, Chapters).
                                      "chapterPictures": ChapterPictureSettings.automatic,
                                      // Whether starts must be frame-exact for each container, taken from the saved Start setting for that extension.
                                      "exactStarts": ["mp4": StartChoice.setting(forExtension: "mp4"),
                                                      "mkv": StartChoice.setting(forExtension: "mkv")],
                                      // Auro-3D tracks the user ticked for each clip, as sorted track numbers.
                                      "auro": clips.map { (joinAuro[$0.id] ?? [:]).keys.sorted() },
                                      // Auro-3D tracks that scanning found, per clip.
                                      "auroDetected": clips.map { auroDetected($0.url).sorted() },
                                      // Auro-3D tracks that scanning could not examine, per clip.
                                      "auroUnchecked": clips.map { auroNotChecked($0.url).sorted() },
                                      // Whether the clip was never examined at all (true means the worker must check it itself).
                                      "auroUnexamined": clips.map { auroUnchecked.contains($0.url) },
                                      // Whether to look up catalogue details for the joined file; the saved Join setting.
                                      "lookup": JoinLookup.isOn(in: UserDefaults.standard),
                                      // Whether the joined file is only partly checked (D-330); off unless turned on.
                                      "quickCheck": UserDefaults.standard.bool(forKey: JoinQuickCheck.key),
                                      // How far the sound of an MP4 or MOV join may drift from its pictures, in ms (D-496); older saved jobs lack it and read as 0.
                                      "mp4SoundDriftLimitMs": JoinSoundDrift.limit,
                                      // What to do when the sound would drift more than that (D-497); older saved jobs lack it and read as "refuse".
                                      "mp4OverLimit": JoinSoundDrift.overLimit]
        joinCheckLines = []
        if beside {
            // Only the Joining tab is locked, until the check ends. The running job's flags, Stop request, progress, status
            // and Run Log are not touched.
            joinChecking = true
            joinInformation = []
        } else {
            // Clear any stop request left over from an earlier job so this one is not stopped at once.
            clearStop()
            // Ask macOS for notification permission now, so the "Join finished" notice can appear later.
            prepareNotifications()
            // Mark the app busy so other actions are disabled and a second job cannot start.
            running = true
            // Mark that this particular busy job is a join (the progress view shows join-specific text).
            joining = true
            // Forget any earlier joined file so the "show in Finder" button does not point at stale output.
            joinedFile = nil
            // Clear information lines from the previous join.
            joinInformation = []
            // Clear the warning flag the worker callback sets when a start is not frame-exact.
            joinWarned = false
            // Reset the progress bar to empty.
            progressValue = 0
            // First status text shown to the user.
            status = "Joining clips…"
            // Empty the Run Log for this job.
            transcript = ""
        }
        // The worker calls are asynchronous; run them in a Task so the main thread (and the UI) stays responsive.
        Task {
            // Make sure the Python tools (ffmpeg, mkvmerge and so on) are installed and usable; stop if setup failed.
            guard beside ? await checkToolsSeparately(script) : await checkTools(script) else {
                // stopJoin releases the reservation and the busy flags, then the Task ends with `return`.
                return stopJoin("Tool setup did not complete. See the Run Log.")
            }
            // Refuse the join if an Auro-3D choice would break protection (for example a track that cannot be examined).
            if let problem = await auroChoiceProblem(clips, chosen: auro, script: script) {
                // Put the reason in the Run Log as well as the status line.
                joinLog(problem)
                // End the join with the same text.
                return stopJoin(problem)
            }
            // Dry run phase: the worker only compares the clips and writes nothing.
            if !beside { status = "Comparing clips…" }
            // Message shown when the comparison process itself fails.
            let failed = "The clips could not be compared. See the Run Log."
            // Message shown when the user declines a dialog; nothing has been written at that point.
            let cancelled = Self.joinCancelledWords
            // `var` because the result is replaced after the user answers pairing or speaker questions.
            guard var check = await compareClips(script, options, name: output.lastPathComponent, separately: beside) else {
                return stopJoin(failed)
            }
            // Free-space result comes first: if there is not enough room, asking further questions would be pointless.
            // Said before any question is asked: pairing or converting only needs more.
            if let space = check.space, !space.enough { return stopJoinForSpace(space.message) }
            // The worker found clips with different track sets and returned a table to let the user pair tracks.
            if let pairing = check.pairing {
                // Show the pairing dialog; nil means Cancel.
                guard let layout = choosePairing(pairing) else { return stopJoin(cancelled) }
                // Send the chosen pairing back so the worker re-checks with it.
                options["layout"] = layout
                // Compare again with the layout in place.
                guard let next = await compareClips(script, options, name: output.lastPathComponent, separately: beside) else {
                    return stopJoin(failed)
                }
                // Use the newer answer from now on.
                check = next
            }
            // Clips with different speaker layouts need a question (keep speakers or up/downmix).
            if check.askSpeakers == true {
                // Carry the worker's Auro-3D findings forward into the options before asking.
                rememberAuro(check, in: &options)
                // Ask the user how to share one track between different speaker layouts.
                guard let speakers = chooseSpeakers(matrix: check.matrixStereo ?? []) else { return stopJoin(cancelled) }
                // Send the answer ("keep" or "mix") back to the worker.
                options["speakers"] = speakers
                // Compare again with the speaker choice applied.
                guard let next = await compareClips(script, options, name: output.lastPathComponent, separately: beside) else {
                    return stopJoin(failed)
                }
                // Use the newer answer.
                check = next
            }
            // Record the Auro-3D findings from the final comparison as well.
            rememberAuro(check, in: &options)
            // Check space again now that every choice is known, because pairing or converting only needs more room.
            // How much room the join needs, on which drive and when, is said before it starts.
            // Stop with the space message if the drive is too full.
            if let space = check.space, !space.enough { return stopJoinForSpace(space.message) }
            // Information lines from the worker plus the space message (compactMap drops the nil when there is none).
            joinInformation = (check.information ?? []) + [check.space?.message].compactMap { $0 }
            // Copy each information line into the Run Log.
            for line in joinInformation { joinLog(line) }
            // For each clip whose start cannot be exact, keep the message (guarding against an out-of-range index).
            for start in check.starts ?? [] where clips.indices.contains(start.clip) && !start.message.isEmpty {
                // Store the note against the clip's id so the list row can show it.
                joinStartNotes[clips[start.clip].id] = start.message
                // Also write it to the Run Log with the file name so the user knows which clip it is about.
                joinLog("\(clips[start.clip].url.lastPathComponent): \(start.message)")
            }
            // Two or more differing sound tracks: one menu for each (D-487). Older workers, and one differing track, use the whole-join box.
            let menus: [JoinCheck.TrackChoice] = JoinAudioChoice.usesPerTrack(trackCount: check.tracks?.value?.count ?? 0)
                ? (check.tracks?.value ?? []) : []
            // Not ready and no way to fix it by converting (a track with no answer at all cannot be joined): list the differences and stop.
            if !check.ready && (menus.isEmpty ? check.options.isEmpty : menus.contains { $0.options.isEmpty }) {
                // Show the exact differences in the Run Log, one per line, with each track's reasons.
                // A worker that groups the reasons (D-512) gives each once, the picture first and then each sound track.
                if let refusal = check.refusal?.value {
                    // The grouped lines go to the Run Log.
                    joinLog(refusal.report.joined(separator: "\n"))
                    // A short plain summary on the status line; details are in the Run Log.
                    return stopJoin(refusal.summary)
                }
                joinLog("These clips cannot be joined:\n" + (check.differences + menus.flatMap { track in
                    JoinAudioChoice.notOffered(from: track.notOffered ?? []).map { "\(track.label): \($0)" } }).joined(separator: "\n"))
                // Short status line; details are in the Run Log.
                return stopJoin("These clips cannot be joined. See the Run Log.")
            }
            // When the audio differs, the person chooses how to make it match BEFORE the details are listed, so the one list below
            // holds the join's own losses plus only those of the chosen answer (D-486, D-487). Nothing is converted without this.
            var chosenAnswer: Int?
            // The answers chosen for the tracks, as positions in the flattened list of every offered answer (see the losses below).
            var chosenAnswers: Set<Int> = []
            // The answer chosen for each output track (output track number, the worker's number for the answer), for the drift figures below.
            var chosenReferences: [(track: Int, answer: Int)] = []
            if !check.ready && !menus.isEmpty {
                // Cancel stops the join.
                guard let picked = chooseTrackConversions(menus) else { return stopJoin(cancelled) }
                chosenReferences = picked.map { ($0.track.output, $0.option.reference) }
                // The job field: the older whole-join answer when every track chose the same thing the whole box offers, else one answer per track.
                switch JoinAudioChoice.jobAnswer(tracks: picked.map { ($0.track.output, $0.option.reference) },
                                                 wholeReferences: check.options.map(\.reference)) {
                case .whole(let reference): options["convertAudioTo"] = reference
                case .perTrack(let answers): options["convertAudioTracks"] = answers
                }
                // Each chosen answer's place after the whole-join answers (which come first in the flattened list).
                var base = check.options.count
                for (index, track) in menus.enumerated() {
                    if let place = track.options.firstIndex(where: { $0.reference == picked[index].option.reference }) { chosenAnswers.insert(base + place) }
                    base += track.options.count
                }
            } else if !check.ready {
                // Cancel stops the join.
                guard let answer = chooseAudioConversion(check.options, differences: check.differences) else { return stopJoin(cancelled) }
                // The worker converts every other clip's audio to match this reference (a clip number, or a lossless choice).
                options["convertAudioTo"] = answer.reference
                // Which of the offered answers it was.
                chosenAnswer = check.options.firstIndex { $0.reference == answer.reference }
            }
            // `losses` is the worker's list of details the joined file would not keep (nil from an older worker).
            if let everything = check.losses?.value {
                // The join's own details plus those of the chosen answer: what is shown is exactly what is agreed (D-113).
                // The answers offered for the whole join, then those of every track: one flat list, so one rule covers both boxes.
                let offered = check.options.map { $0.losses?.value ?? [] } + menus.flatMap { $0.options.map { $0.losses?.value ?? [] } }
                let losses = menus.isEmpty
                    ? JoinAudioChoice.lossesToAgree(all: everything, answers: offered, chosen: chosenAnswer)
                    : JoinAudioChoice.lossesToAgree(all: everything, answers: offered, chosen: chosenAnswers)
                // The list is shown before the join starts, and what is shown is exactly what is agreed (D-113).
                // Track notices that are not details of the clips (an unpaired track) are said in the same dialog.
                // Notices that say a track is left out (not details of clips) are included in the same dialog.
                let others = (check.notices ?? []).filter { $0.hasSuffix(" is left out.") }
                // Only ask when there is something to say.
                if !losses.isEmpty || !others.isEmpty {
                    // Show what would be lost and ask; cancelling stops the join before anything is written.
                    guard approveJoinLosses(losses, others: others, format: format, keepsAll: check.keepsAll) else {
                        // The user declined.
                        return stopJoin(cancelled)
                    }
                    // Allow plain (unnamed) chapters when the format cannot keep the clip chapter names.
                    options["allowPlainChapters"] = true
                    // Tell the worker the user accepted the details loss.
                    options["acceptDetailLoss"] = true
                    // Send the ids of the accepted losses so the worker can verify exactly what was agreed.
                    options["acceptedLosses"] = LossNotice.ids(LossNotice.agreeable(losses))
                    // Send the full loss objects so the worker's record matches what the dialog showed.
                    options["acceptedLossItems"] = LossNotice.jsonObjects(LossNotice.agreeable(losses))
                }
            // An older worker sends only plain-text notices, so approve with a simpler dialog.
            } else if let notices = check.notices, !notices.isEmpty {
                // An older worker sends only the notices, and approves by the one flag.
                // Ask once; cancelling stops the join.
                guard approveLeftOut(notices) else { return stopJoin(cancelled) }
                // Same two flags the newer path sets, because the older worker uses them.
                options["allowPlainChapters"] = true
                options["acceptDetailLoss"] = true
            }
            // Drift above the person's limit (D-497): from the join as it stands when nothing is converted, else from the answer chosen.
            // With two or more differing tracks each answer's figures assume the OTHER tracks take their recommended answers, so they are
            // the figures of the join only when every track is on its recommended answer; for any other combination nothing is shown here
            // (a figure for a different join would be wrong) and the run itself reports the real figures if they are over the limit.
            let driftOffered: [JoinSoundDrift.Item] = {
                // Nothing converted: the join as it stands.
                if check.ready { return check.drift?.value?.items ?? [] }
                // One differing track: the whole-join answer chosen carries the figures of the whole join.
                if menus.isEmpty { return chosenAnswer.flatMap { check.options.indices.contains($0) ? check.options[$0].drift?.value : nil } ?? [] }
                // Every track on its recommended answer: any one of them lists the figures of that whole combination.
                guard let first = menus.first, let pickedFirst = chosenReferences.first(where: { $0.track == first.output }),
                      menus.allSatisfy({ menu in menu.options.first { $0.recommended }?.reference == chosenReferences.first { $0.track == menu.output }?.answer }),
                      let option = first.options.first(where: { $0.reference == pickedFirst.answer }) else { return [] }
                // That combination's figures.
                return option.drift?.value ?? []
            }()
            if !driftOffered.isEmpty {
                // The choice in force when the check was made.
                let overMode = options["mp4OverLimit"] as? String ?? "refuse"
                // Keep with a warning: said plainly in the join box and the Run Log, no question.
                for line in JoinSoundDrift.warningLines(mode: overMode, offered: driftOffered) {
                    // A check made beside a queue could not use the Run Log, so it is said again when the join runs.
                    if beside { joinCheckLines.append(line) } else { joinInformation.append(line); joinLog(line) }
                }
                // Ask each time: the figures are shown and the join goes ahead only on a deliberate click.
                let toAgree = JoinSoundDrift.itemsToAgree(mode: overMode, offered: driftOffered)
                if !toAgree.isEmpty {
                    switch approveSoundDrift(toAgree) {
                    case .joinAnyway:
                        // Exactly these figures are agreed; the worker refuses a drift above them.
                        options["agreedDrift"] = JoinSoundDrift.agreedIds(toAgree)
                    case .chooseMKV:
                        // Nothing is made; MKV keeps the sound exact.
                        return stopJoin("Nothing was saved. Choose MKV as the format to keep the sound exact.")
                    case .cancel:
                        // The user declined.
                        return stopJoin(cancelled)
                    }
                }
            }
            // Starts that were moved to a keyframe and that need the user's approval (ask == true), with an index check.
            let moved = (check.starts ?? []).filter { $0.ask == true && clips.indices.contains($0.clip) }
            // Only prompt when at least one start has moved.
            if !moved.isEmpty {
                // Show each moved start with its clip name and message.
                guard approveKeyframeStarts(moved.map { "\(clips[$0.clip].url.lastPathComponent): \($0.message)" }) else {
                    // Declined: stop without writing.
                    return stopJoin(cancelled)
                }
                // What was approved is what the join does: those sections start at the keyframe, with no other way tried
                // first, and the space it needs is worked out for that plan.
                // Copy the trims out of options so they can be changed and written back.
                var chosen = options["trims"] as? [[String: String]] ?? []
                // For each approved clip (index must still be valid)...
                for start in moved where chosen.indices.contains(start.clip) {
                    // ...force the keyframe method so no other way is tried first.
                    chosen[start.clip]["method"] = "keyframe"
                    // Mark it approved so the worker does not ask or change its mind.
                    chosen[start.clip]["approvedKeyframe"] = "1"
                }
                // Write the changed trims back into the options.
                options["trims"] = chosen
            }
            // Stop if the user pressed Stop meanwhile, and make sure the options can be turned into JSON text.
            // (The Stop button belongs to the running job, so a check made beside a queue ignores it.)
            guard beside || !stopRequested, let json = jsonString(options) else {
                // Short failure text; nothing has been written.
                return stopJoin("The join could not be started.")
            }
            // Everything passed. The options are frozen in a job; the caller runs it now or keeps it for the queue.
            let agreed = (options["acceptedLosses"] as? [String])?.count ?? 0
            let cut = trims.filter { !($0["start"] ?? "").isEmpty || !($0["end"] ?? "").isEmpty }.count
            let summary = ["Join", clips.count == 1 ? "1 clip" : "\(clips.count) clips", format.uppercased(),
                           cut == 0 ? nil : "\(cut) trimmed",
                           options["lookup"] as? Bool == true ? "catalog lookup" : nil,
                           agreed == 0 ? nil : LossNotice.agreedLine(agreed)].compactMap { $0 }.joined(separator: " · ")
            let setup = JoinSetup(clips: clips, ranges: ranges, unit: unit, auro: auro, format: format,
                                  folder: chosenFolder, typedName: typedName,
                                  // Said again when the join runs; a check made beside a queue could not use the Run Log.
                                  notes: beside ? joinCheckLines : joinInformation,
                                  protectsUnchecked: AudioSettings.protectsUnchecked)
            proceed(script, QueuedRemux(source: sources[0], folder: planned.folder,
                                        destinationKey: OutputNamer.reservationKey(folder: planned.folder, name: planned.plan.name),
                                        trashesSourceAfterExport: false, settingsSummary: summary,
                                        arguments: ["--join", json], agreedCount: agreed, outputName: planned.plan.name,
                                        jobKind: .join, joinInputs: sources, joinSetup: setup))
        }
    }

    // Stops a join because the drive is too full. Input: the worker's space message. Output: sets
    // joinInformation and the Run Log, then ends the join with a fixed status line.
    private func stopJoinForSpace(_ message: String) {
        // Show the message in the join information area.
        joinInformation = [message]
        // Also add it to the Run Log.
        joinLog(message)
        // End the join (releases the reservation and the busy flags).
        stopJoin("Not enough free space to join. Nothing was written.")
    }

    /// Ends a join before anything has been written. Input: the status text to show. Always releases the name
    /// reservation, clears the stop flag and the busy flags so the app can accept new work.
    /// Stop a join before anything is written and say why.
    private func stopJoin(_ message: String) {
        // A check made beside a running queue: let go of the name and the tab, and tell the person in a window, because the
        // status line and Run Log belong to the running job. A cancel needs no window.
        if joinChecking {
            joinReservation = nil
            joinChecking = false
            if message != Self.joinCancelledWords { tellAboutQueueAdd(message, beside: true, detail: joinCheckLines) }
            return
        }
        // Nothing has been written at this point, so a requested stop is simply honoured.
        // If the user pressed Stop, the status says so; otherwise show the given reason.
        status = stopRequested ? "Joining stopped. Nothing was saved." : message
        // Release the output name.
        joinReservation = nil
        // Clear the in-progress name.
        joiningName = nil
        // Reset the stop request.
        clearStop()
        // No longer joining.
        joining = false
        // No longer busy.
        running = false
    }

    /// The sentence for a join check the person cancelled.
    private static let joinCancelledWords = "Joining cancelled. Nothing was written."

    /// A line of a join check: in the Run Log, or, for a check made beside a running queue, kept for the queued join and
    /// for the window that reports a failure.
    private func joinLog(_ line: String) {
        if joinChecking { joinCheckLines.append(line) } else { transcript.append(line + "\n") }
    }

    /// Ask the worker how clips differ. Inputs: worker script, options dictionary, and a display name for the
    /// log. Output: the parsed JoinCheck, or nil if the options cannot be encoded or the worker failed.
    /// Ask the worker how these clips differ. It writes no output file. Television recordings are copied first, as
    /// temporary files in a staging folder beside the output, and the worker removes them afterwards.
    /// `separately` is for a check made beside a running queue: it runs in its own process that the Stop button does not
    /// touch, and its output goes to the check's own lines, not the Run Log.
    private func compareClips(_ script: URL, _ options: [String: Any], name: String, separately: Bool = false) async -> JoinCheck? {
        // Options become a JSON string passed as one argument; nil when JSON cannot represent the options.
        guard let json = jsonString(options) else { return nil }
        // `--join-check` is the dry-run mode: nothing is written and the result arrives as a MEEDYA_JOIN_CHECK line.
        let arguments = ["--join-check", json]
        if separately {
            let result = await runSeparately(script, arguments: arguments, name: name)
            for line in result.lines where !line.hasPrefix("MEEDYA_") { joinCheckLines.append(line) }
            guard result.succeeded else { return nil }
            // The last comparison line wins, as in a normal run.
            return result.lines.last { $0.hasPrefix("MEEDYA_JOIN_CHECK=") }.flatMap {
                try? JSONDecoder().decode(JoinCheck.self, from: Data($0.dropFirst("MEEDYA_JOIN_CHECK=".count).utf8))
            }
        }
        // Filled in by the callback below when the worker prints its result.
        var check: JoinCheck?
        let checked = await run(script, arguments: arguments, name: name, stoppable: true,
                                // Progress is ignored for a comparison; the closure is required but empty.
                                joinCheck: { check = $0 }) { _ in }
        // Only trust the result if the worker exited successfully.
        return checked ? check : nil
    }

    /// Tool setup for a check made beside a running queue: already done once this session, else run in its own process.
    private func checkToolsSeparately(_ script: URL) async -> Bool {
        if toolsChecked { return true }
        let result = await runSeparately(script, arguments: ["--setup-tools"], name: "Tool setup")
        for line in result.lines where !line.hasPrefix("MEEDYA_") { joinCheckLines.append(line) }
        toolsChecked = result.succeeded
        return result.succeeded
    }

    /// Runs the worker once in its own process, for a check made while a queue is running (D-315 point 7). Unlike `run`,
    /// it shares nothing with the running job: not the Stop handle, the estimator, the Run Log, the saved-file note or the
    /// progress. The worker's lines come back to the caller (the most it keeps is 4,000), and nothing is shown. It sends
    /// no catalogue keys, so it is for checks that read files only (the join check, the tag read, tool setup).
    private func runSeparately(_ script: URL, arguments: [String], name: String) async -> (succeeded: Bool, lines: [String]) {
        ThisCopy.exportEnvironment()
        let worker = Process()
        let pipe = Pipe()
        let settingsPipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, "--settings-input"] + arguments
        worker.environment = workerEnvironment(protectUnchecked: nil)
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        worker.standardInput = settingsPipe
        worker.standardOutput = pipe
        worker.standardError = pipe
        do {
            // The same first line of settings a normal run sends, without catalogue keys; the name is for the worker's log.
            let settings = try JSONEncoder().encode(["key": "", "pin": "", "runToken": UUID().uuidString, "jobName": name])
            try worker.run()
            try? pipe.fileHandleForWriting.close()
            try? settingsPipe.fileHandleForReading.close()
            let input = settingsPipe.fileHandleForWriting
            _ = fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)
            try input.write(contentsOf: settings + Data("\n".utf8))
            try? input.close()
        } catch {
            return (false, ["The check could not be started: \(WorkerDiagnostics.reason(error))"])
        }
        // Read away from the main thread; the lines are handed back when the worker ends.
        let lines = await Task.detached(priority: .userInitiated) { () -> [String] in
            var kept: [String] = []
            do {
                for try await line in pipe.fileHandleForReading.bytes.lines {
                    // Result lines are always kept; ordinary text stops at a limit so a flood cannot grow without end.
                    if line.hasPrefix("MEEDYA_") || kept.count < 4_000 { kept.append(line) }
                }
            } catch {}
            return kept
        }.value
        worker.waitUntilExit()
        try? pipe.fileHandleForReading.close()
        return (worker.terminationStatus == 0, lines)
    }

    /// Merge detected and unchecked Auro-3D tracks from a comparison into the options for later calls.
    /// Add what a comparison found to what later comparisons and the join are given, so that none of them treats a
    /// track as less protected.
    private func rememberAuro(_ check: JoinCheck, in options: inout [String: Any]) {
        // Loop over the two key/value pairs: option key and what the worker found for each clip.
        for (key, found) in [("auroDetected", check.auroDetected), ("auroUnchecked", check.auroUnchecked)] {
            // Skip if the worker sent nothing or the clip count does not match, rather than risk crossing clips.
            guard let found, let shown = options[key] as? [[Int]], shown.count == found.count else { continue }
            // Union per clip (Set union, sorted back to an array) so earlier findings are never lost.
            options[key] = zip(shown, found).map { Set($0).union($1).sorted() }
        }
    }

    /// Builds a modal pairing table and returns the choice, or nil when cancelled. Input: the worker's pairing
    /// description (clip names, rows of output tracks, and for each clip the possible source tracks).
    /// Output: one dictionary per row with type, template and the chosen source track tag per clip.
    /// Show which track of each clip makes up each output track, and let the user change it.
    private func choosePairing(_ pairing: JoinCheck.Pairing) -> [[String: Any]]? {
        // The most the sheet may measure on this screen (visible area less a margin), so it can never run off the screen.
        let room = SheetSizing.largest(on: SheetSizing.screenSize())
        // Points the alert itself uses around the table (its padding and icon column), so the table is sized to what is left.
        let alertChromeWidth: CGFloat = 170
        // Points the alert uses above and below the table (title, text, buttons).
        let alertChromeHeight: CGFloat = 300
        // The widest the row-name column may be.
        let labelWidth: CGFloat = 200
        // Gap between columns, in points (also given to the grid below).
        let columnGap: CGFloat = 12
        // Width left for the clip columns after the row-name column and the gaps.
        let spare = room.width - alertChromeWidth - labelWidth - columnGap * CGFloat(pairing.clips.count + 1)
        // Each clip column: an equal share of the spare width, never narrower than 120 or wider than 260 points. When even 120
        // does not fit (many clips) the table scrolls sideways instead.
        let columnWidth = min(max(spare / CGFloat(max(pairing.clips.count, 1)), 120), 260)
        // Header row: "Output track" then one numbered column per clip; long names are cut with the full name in the tooltip.
        let headerCells: [NSView] = [NSTextField(labelWithString: "Output track")] + pairing.clips.enumerated().map { entry in
            // The full numbered clip name.
            let full = "\(entry.offset + 1). \(entry.element)"
            // A plain label.
            let field = NSTextField(labelWithString: full)
            // Cut the end with an ellipsis when too long.
            field.lineBreakMode = .byTruncatingTail
            // Hover shows the full clip name.
            field.toolTip = full
            // Same width as the choices below so the column lines up.
            field.widthAnchor.constraint(equalToConstant: columnWidth).isActive = true
            // Hand the label back to `map`.
            return field
        }
        // Header row of the table.
        var rows: [[NSView]] = [headerCells]
        // One popup per clip per row, kept so the answers can be read after the dialog closes.
        var menus: [[NSPopUpButton]] = []
        // Keeps each popup's tooltip in step with its choice for as long as the dialog lives.
        var tooltipKeepers: [PairingTooltipKeeper] = []
        // Keep the keepers alive until this function returns, which is after the dialog closes (even on Cancel).
        defer { withExtendedLifetime(tooltipKeepers) {} }
        // One row per track of the joined file.
        for row in pairing.rows {
            // Row label, e.g. "Audio: English".
            let label = NSTextField(labelWithString: "\(row.type == "audio" ? "Audio" : "Subtitles"): \(row.label)")
            // Cut a long row name instead of widening the table; the full name is in the tooltip.
            label.lineBreakMode = .byTruncatingTail
            // Hover shows the full row name.
            label.toolTip = label.stringValue
            // The row-name column has one fixed width.
            label.widthAnchor.constraint(equalToConstant: labelWidth).isActive = true
            // One popup per clip (column), each listing that clip's candidate tracks.
            let buttons = row.cells.enumerated().map { column, cell in
                // An NSPopUpButton is the standard macOS drop-down menu.
                let button = NSPopUpButton()
                // Each choice becomes a menu item carrying its track index in `tag`, so the answer is read from the tag.
                for choice in cell.choices {
                    // No action: the value is read only when the dialog closes.
                    let item = NSMenuItem(title: choice.label, action: nil, keyEquivalent: "")
                    // The tag is what we read back later, not the title.
                    item.tag = choice.index
                    // Add to the popup's menu.
                    button.menu?.addItem(item)
                }
                // Select the worker's suggested choice.
                button.selectItem(withTag: cell.selected)
                // VoiceOver label so the control is announced with its row and clip.
                button.setAccessibilityLabel("\(row.label) from \(pairing.clips[column])")
                // A shortened title keeps its full text available on hover, and follows the choice when it changes.
                tooltipKeepers.append(PairingTooltipKeeper(button))
                // Narrower on small screens so the table fits; long titles are cut by the popup itself.
                button.widthAnchor.constraint(equalToConstant: columnWidth).isActive = true
                // Hand the finished button back to `map`.
                return button
            }
            // Remember this row's buttons.
            menus.append(buttons)
            // Add the grid row: label then the buttons.
            rows.append([label] + buttons)
        }
        // NSGridView lays out rows and columns for us.
        let grid = NSGridView(views: rows)
        // Row spacing in points.
        grid.rowSpacing = 6
        // Column spacing in points.
        grid.columnSpacing = columnGap
        // Give the grid its natural size, as a scroll view's document view needs a frame.
        grid.setFrameSize(grid.fittingSize)
        // Scroll view limited by the screen (less the alert's own space), and at most 420 points tall, so a big table scrolls
        // sideways or up and down while the heading and the buttons stay in view.
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0,
                                                width: min(grid.fittingSize.width + 16, room.width - alertChromeWidth),
                                                height: min(grid.fittingSize.height + 16, 420, max(room.height - alertChromeHeight, 120))))
        // Show the grid inside the scroll view.
        scroll.documentView = grid
        // Allow vertical scrolling.
        scroll.hasVerticalScroller = true
        // Hide the scroll bars until needed, so an always-shown bar does not take width and force a needless sideways scroll.
        scroll.autohidesScrollers = true
        // Allow horizontal scrolling.
        scroll.hasHorizontalScroller = true
        // Transparent background so the dialog colour shows through.
        scroll.drawsBackground = false
        // The dialog is an NSAlert with the table as its accessory view.
        let alert = NSAlert()
        // Dialog title.
        alert.messageText = "Check how the tracks are paired"
        // Explanation of what the rows mean and what the default does for a clip lacking audio.
        alert.informativeText = "Each row is one track in the joined file. Choose what each clip contributes. "
            + "A clip without its own audio track repeats one of its other audio tracks unless you choose Silence."
        // Place the table in the dialog.
        alert.accessoryView = scroll
        // First button is the default (return key).
        alert.addButton(withTitle: "Use This Pairing")
        // Cancel, bound to the Escape key ("\u{1b}").
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // Cancel (anything other than the first button) returns nil so the join stops.
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        // Pair each row with its buttons and read the chosen tags.
        return zip(pairing.rows, menus).map { row, buttons in
            // Result dictionary, in the form the worker's layout option expects.
            ["type": row.type, "template": row.template, "cells": buttons.map { $0.selectedTag() }]
        }
    }

    /// Asks how clips with different speaker layouts (for example 5.1 and stereo) share one track. Returns "keep",
    /// "mix", or nil when cancelled.
    /// Ask how clips with different speaker layouts share one track.
    private func chooseSpeakers(matrix: [String] = []) -> String? {
        // Standard macOS alert dialog.
        let alert = NSAlert()
        // Title.
        alert.messageText = "The clips have different speaker layouts"
        // Plain-language description of both choices.
        alert.informativeText = "Keep Speakers: a clip with fewer speakers plays from the matching ones and the rest "
            + "stay silent. Nothing is squeezed into fewer speakers.\n\nUpmix or Downmix: sound is spread across "
            + "more speakers, or folded into fewer, to match the chosen format."
        // Stereo tracks that hold folded-in surround: say what upmixing does to them and what it cannot do (D-488).
        if let note = JoinAudioChoice.matrixNote(matrix) { alert.informativeText += "\n\n" + note }
        // First button: keep the speakers as they are.
        alert.addButton(withTitle: "Keep Speakers")
        // Second button: let the worker upmix or downmix.
        alert.addButton(withTitle: "Upmix or Downmix")
        // Cancel with the Escape key.
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // runModal blocks until a button is pressed and returns which one.
        switch alert.runModal() {
        // First button maps to the worker value "keep".
        case .alertFirstButtonReturn: return "keep"
        // Second button maps to "mix".
        case .alertSecondButtonReturn: return "mix"
        // Cancel (third button) gives nil.
        default: return nil
        }
    }

    /// Shows what the joined file would not keep, before anything runs. Inputs: the lost-detail list, extra
    /// notices, the output format and which formats would keep everything. Returns true only if the user agrees to
    /// continue. It always asks, because joining never replaces a clip, so the "remember my choice" shortcut
    /// used elsewhere does not apply.
    /// Show what the joined file would not keep, before the join starts. Joining never moves or replaces a clip, so
    /// the remembered choice for cosmetic details does not apply here: it always asks.
    private func approveJoinLosses(_ losses: [LossItem], others: [String], format: String, keepsAll: [String]?) -> Bool {
        // Upper-case format name for the message ("MKV").
        let name = format.uppercased()
        // Different first sentence depending on whether details or whole tracks are lost.
        var message = losses.isEmpty
            ? "The joined \(name) would leave some tracks out. Your clips are not changed."
            : "The joined \(name) would not keep \(LossNotice.detailsWord(losses.count)). Your clips are not changed."
        // Append the list of lost details.
        if !losses.isEmpty { message += "\n\n" + LossNotice.summary(losses) }
        // Append the track notices.
        if !others.isEmpty { message += "\n\n" + others.joined(separator: "\n") }
        // Some losses can never be agreed to (they would break the file's integrity); then no Continue button is offered.
        let mayContinue = losses.allSatisfy(\.canBeAgreed)
        // Explain why there is no Continue.
        if !mayContinue { message += "\n" + LossNotice.notAgreeable }
        // Only the formats the worker checked and found to keep every detail are named; otherwise nothing is said.
        // Suggest switching format only for formats the worker verified keep everything.
        if let line = LossNotice.joinSwitchLine(keepsAll: keepsAll) { message += "\n" + line }
        // A shared dialog class shows the list; the user's answer comes back as an enum.
        return LossDialog.ask(title: "Some details cannot be kept", message: message, items: losses, headings: [:],
                              // Continue button only when every loss may be agreed.
                              proceedTitle: mayContinue ? "Continue Without Them" : nil,
                              // No switch button, and the remember option is off for joins.
                              switchTitle: nil, rememberOffered: false).answer == .proceed
    }

    /// Older-worker fallback dialog: shows plain notices and asks Continue or Cancel. Returns true to continue.
    /// Anything the output would not carry needs approval first (for a worker that does not list the details).
    private func approveLeftOut(_ notices: [String]) -> Bool {
        // Standard alert.
        let alert = NSAlert()
        // Title.
        alert.messageText = "Some source information will be left out"
        // Notices, one per line.
        alert.informativeText = notices.joined(separator: "\n")
        // Tell the user how to avoid the loss.
        alert.informativeText += "\n\nTo change the output format instead, cancel, choose another format and join again."
        // Continue is not the default and has no shortcut, so a stray return key does not accept losses.
        alert.addButton(withTitle: "Continue").keyEquivalent = ""
        // Cancel is bound to Escape.
        alert.addButton(withTitle: "Cancel and Change Format").keyEquivalent = "\u{1b}"
        // Continue only when the first button was pressed.
        return alert.runModal() == .alertFirstButtonReturn
    }

    /// The three ways out of the sound drift box (D-497).
    private enum DriftAnswer { case joinAnyway, chooseMKV, cancel }

    /// Shows how far the sound may be from its pictures and asks whether to join anyway. Input: the drifts to agree to. Output: the answer.
    /// Return does not choose "Join anyway"; it needs a deliberate click.
    private func approveSoundDrift(_ items: [JoinSoundDrift.Item]) -> DriftAnswer {
        // Standard alert.
        let alert = NSAlert()
        // Plain title.
        alert.messageText = items.count == 1 ? "The sound would be off by more than your limit" : "Some sound would be off by more than your limit"
        // The figures and what each button does.
        alert.informativeText = JoinSoundDrift.agreementText(items)
        // Not the default button on purpose: an empty key equivalent.
        alert.addButton(withTitle: "Join anyway").keyEquivalent = ""
        // The safe answer is the one Return gives.
        alert.addButton(withTitle: "Choose MKV").keyEquivalent = "\r"
        // Cancel with Escape.
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // Which button was pressed.
        switch alert.runModal() {
        case .alertFirstButtonReturn: return .joinAnyway
        case .alertSecondButtonReturn: return .chooseMKV
        default: return .cancel
        }
    }

    /// Asks before a long join when some starts will be placed on the nearest keyframe instead of exactly.
    /// Input: one message per clip. Returns true to continue.
    /// A start the person expected to be exact cannot be: ask before a long join, not after it.
    private func approveKeyframeStarts(_ lines: [String]) -> Bool {
        // Standard alert.
        let alert = NSAlert()
        // Singular or plural title.
        alert.messageText = lines.count == 1 ? "One start cannot be exact" : "Some starts cannot be exact"
        // All the messages, separated by blank lines.
        alert.informativeText = lines.joined(separator: "\n\n")
        // Not the default button on purpose.
        alert.addButton(withTitle: "Start at the Keyframe").keyEquivalent = ""
        // Cancel with Escape.
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // True only for "Start at the Keyframe".
        return alert.runModal() == .alertFirstButtonReturn
    }

    /// The join's arguments with the sound drifts the person agreed to added (D-497). Inputs: the worker arguments (`--join`, then the job as
    /// JSON) and the drifts agreed to. Output: the same arguments with `agreedDrift` set, or nil when the job cannot be read.
    private func argumentsAgreeing(_ arguments: [String], to items: [JoinSoundDrift.Item]) -> [String]? {
        // The job is the text after --join.
        guard let at = arguments.firstIndex(of: "--join"), arguments.indices.contains(at + 1),
              var options = (try? JSONSerialization.jsonObject(with: Data(arguments[at + 1].utf8))) as? [String: Any] else { return nil }
        // Exactly these figures are agreed.
        options["agreedDrift"] = JoinSoundDrift.agreedIds(items)
        // Back to text.
        guard let json = jsonString(options) else { return nil }
        var changed = arguments
        changed[at + 1] = json
        return changed
    }

    // Turn a dictionary into JSON text for the worker's command line. Returns nil if it contains a value JSON
    // cannot hold (for example a non-finite number).
    private func jsonString(_ object: [String: Any]) -> String? {
        // try? turns a thrown encoding error into nil.
        guard let data = try? JSONSerialization.data(withJSONObject: object) else { return nil }
        // Bytes to UTF-8 text.
        return String(data: data, encoding: .utf8)
    }

    /// Asks how to make clip audio match when it differs. Returns the index of the chosen reference, or nil on cancel.
    /// Nothing is converted without this approval.
    /// Ask how to make the audio match. Nothing is converted without this approval.
    private func chooseAudioConversion(_ choices: [JoinCheck.Option], differences: [String]) -> JoinCheck.Option? {
        // ConversionPrompt builds the dialog and records the selected option; the Setting chooses which radio is on first and the
        // worker's "Not offered" lines say why other answers are missing.
        let prompt = ConversionPrompt(choices, notOffered: JoinAudioChoice.notOffered(from: differences),
                                      preselect: UserDefaults.standard.string(forKey: JoinAudioChoice.key))
        // Cancel gives nil.
        guard prompt.alert.runModal() == .alertFirstButtonReturn else { return nil }
        // The selected option: its reference tells the worker which clip's audio format to match (or which lossless choice), and its
        // own losses are agreed in the one list that follows.
        return prompt.selected
    }

    /// Asks what each differing sound track becomes (two or more tracks). Returns each track with its chosen answer, or nil on cancel.
    /// Nothing is converted without this approval.
    private func chooseTrackConversions(_ tracks: [JoinCheck.TrackChoice]) -> [(track: JoinCheck.TrackChoice, option: JoinCheck.Option)]? {
        // TrackConversionPrompt builds the box; the Setting chooses what each menu shows first.
        let prompt = TrackConversionPrompt(tracks, preselect: UserDefaults.standard.string(forKey: JoinAudioChoice.key))
        // Cancel gives nil.
        guard prompt.alert.runModal() == .alertFirstButtonReturn else { return nil }
        // One answer for each track.
        return prompt.selections
    }

    /// Runs the one ready input straight away, ahead of the waiting queue. Preconditions: `canRemuxNow` is true
    /// and the Python worker can be found. Side effects: turns the first runnable input into a queued job
    /// (prepareJobs) and starts it with no waiting jobs included.
    /// Public entry point used by the "Remux Now" button.
    /// Prepare and run the single ready input independently of waiting queue jobs.
    func remuxNow() {
        // Stop silently if the button should be disabled, no worker script is found, or no job could be prepared.
        guard canRemuxNow, let script = jobEngine(),
              case let jobs = prepareJobs(runnable), !jobs.isEmpty else { return }
        // Run all of this file's jobs (its IAMF copy, if asked for, then the normal one); passing them tells startRun
        // not to take jobs from the waiting queue.
        startRun(script, alone: jobs)
    }

    // MARK: Time Machine drive (D-342, issue #537)

    /// Asks the question about a running backup and returns the answer. "Always do this" switches the setting on, and only
    /// for "Stop the Backup": a "Leave It Running" is never kept as a standing choice.
    private func askAboutTimeMachine(jobNames: [String], assessment: TimeMachineAssessment) -> TimeMachineAnswer {
        let alert = NSAlert()
        alert.messageText = TimeMachineText.dialogTitle
        alert.informativeText = TimeMachineText.dialogBody(jobNames: jobNames, volume: assessment.volumeName, backup: assessment.backupName)
        // The first button is the default: leaving the backup alone is the safe choice.
        alert.addButton(withTitle: TimeMachineText.leaveButton)
        alert.addButton(withTitle: TimeMachineText.stopButton)
        alert.showsSuppressionButton = true
        alert.suppressionButton?.title = TimeMachineText.alwaysBox
        let stop = alert.runModal() == .alertSecondButtonReturn
        if stop && alert.suppressionButton?.state == .on {
            UserDefaults.standard.set(true, forKey: TimeMachineRules.settingKey)
        }
        return stop ? .stop : .leave
    }

    /// Looks up the output folders against the Time Machine drive, away from the window: each `tmutil` and `diskutil` call can
    /// wait up to five seconds, which on the main thread would freeze the window (#542).
    private func timeMachineAssessments(for folders: [String]) async -> [String: TimeMachineAssessment] {
        let runner = TimeMachineRunner.live()
        return await Task.detached {
            var found: [String: TimeMachineAssessment] = [:]
            for folder in folders { found[folder] = TimeMachineCheck.assess(outputPath: folder, runner: runner, volumes: .live) }
            return found
        }.value
    }

    /// Returns the jobs with the person's answer in each one that saves to the Time Machine drive. One question covers
    /// all of them. With standing permission, or when the app cannot tell, nothing is asked. The look-up runs away from
    /// the window; only the question itself is asked on it.
    private func timeMachineAnswers(for jobs: [QueuedRemux]) async -> [QueuedRemux] {
        guard !TimeMachineRules.permissionGiven(UserDefaults.standard) else { return jobs }
        var jobs = jobs
        // One look-up for each different folder.
        var folders: [String] = []
        for job in jobs where job.timeMachineAnswer == nil && !folders.contains(job.folder.path) { folders.append(job.folder.path) }
        guard !folders.isEmpty else { return jobs }
        let cache = await timeMachineAssessments(for: folders)
        var asked: [Int] = []
        var first: TimeMachineAssessment?
        for index in jobs.indices where jobs[index].timeMachineAnswer == nil {
            guard let assessment = cache[jobs[index].folder.path] else { continue }
            if TimeMachineRules.asksWhenAdded(assessment.verdict, permission: false) {
                asked.append(index)
                first = first ?? assessment
            }
        }
        guard let first, !asked.isEmpty else { return jobs }
        let answer = askAboutTimeMachine(jobNames: asked.map { jobs[$0].name }, assessment: first)
        for index in asked { jobs[index].timeMachineAnswer = answer }
        return jobs
    }

    /// Whether the Time Machine question for waiting jobs is being worked out, so two are never open together.
    private var timeMachineAsking = false

    /// Asks the Time Machine question for the waiting jobs that were never asked, away from the window, and keeps the answers
    /// in the jobs. A job that starts before the answer is in asks at its own start, as before (D-342).
    /// - Parameter ids: the jobs to ask about; nil means every waiting job.
    private func askTimeMachineForWaitingJobs(_ ids: Set<UUID>? = nil) async {
        guard !timeMachineAsking else { return }
        let waiting = pendingJobs.filter { $0.timeMachineAnswer == nil && (ids?.contains($0.id) ?? true) }
        guard !waiting.isEmpty else { return }
        timeMachineAsking = true
        defer { timeMachineAsking = false }
        for job in await timeMachineAnswers(for: waiting) where job.timeMachineAnswer != nil {
            if let index = pendingJobs.firstIndex(where: { $0.id == job.id }) {
                pendingJobs[index].timeMachineAnswer = job.timeMachineAnswer
            }
        }
    }

    /// Starts the question for jobs just added, without waiting for it.
    private func askTimeMachineSoon(for jobs: [QueuedRemux]) {
        let ids = Set(jobs.map(\.id))
        Task { await askTimeMachineForWaitingJobs(ids) }
    }

    /// Just before a job starts: stops a running backup when that is allowed and the job saves to the Time Machine drive.
    /// Returns whether a backup was stopped, and the answer if the person was asked here (a job run straight away).
    /// Never turns Time Machine off and never needs a password; a failure of either tool means nothing is stopped.
    private func prepareTimeMachine(for job: QueuedRemux, answer: TimeMachineAnswer?, runNow: Bool)
        async -> (stopped: Bool, asked: TimeMachineAnswer?) {
        let folder = job.folder.path
        let runner = TimeMachineRunner.live()
        let assessment = await Task.detached { TimeMachineCheck.assess(outputPath: folder, runner: runner, volumes: .live) }.value
        if assessment.verdict == .unknown {
            appendToTranscript(TimeMachineRules.lineCannotTell + "\n")
            return (false, nil)
        }
        guard assessment.verdict == .same else { return (false, nil) }
        let running = await Task.detached { TimeMachineCheck.isBackupRunning(runner: runner) }.value ?? false
        var action = TimeMachineRules.atJobStart(.same, backupRunning: running,
                                                 permission: TimeMachineRules.permissionGiven(UserDefaults.standard),
                                                 answer: answer ?? job.timeMachineAnswer, runNow: runNow)
        var asked: TimeMachineAnswer?
        if action == .ask {
            asked = askAboutTimeMachine(jobNames: [job.name], assessment: assessment)
            action = asked == .stop ? .stop : .nothing
        }
        switch action {
        case .stop:
            let stopped = await Task.detached {
                TimeMachineCheck.stopRunningBackup(runner: runner, wait: { Thread.sleep(forTimeInterval: $0) })
            }.value
            appendToTranscript(TimeMachineRules.lineAfterStop(stopped: stopped) + "\n")
            return (stopped, asked)
        case .leaveAndSay:
            appendToTranscript(TimeMachineRules.lineLeftRunning + "\n")
            return (false, asked)
        case .nothing, .ask:
            return (false, asked)
        }
    }

    /// When a job that had a backup stopped ends: says so in the Run Log if macOS started another one meanwhile.
    private func noteTimeMachineAtJobEnd() async {
        let runner = TimeMachineRunner.live()
        let running = await Task.detached { TimeMachineCheck.isBackupRunning(runner: runner) }.value ?? false
        if let line = TimeMachineRules.lineAtJobEnd(stoppedEarlier: true, backupRunningNow: running) {
            appendToTranscript(line + "\n")
        }
    }

    /// True from the press of Run Queue until the queue has started, so a second press does nothing.
    private var queueStarting = false

    /// Runs every waiting remux job one after another. Does nothing if a job is already running or the queue is empty.
    /// Public entry point used by the "Run Queue" button.
    /// Start a sequential run of the waiting remux jobs.
    func runQueue() {
        // Same guards as remuxNow: not busy, something waiting, and a worker script available.
        guard !running, !queueStarting, !pendingJobs.isEmpty, let script = jobEngine() else { return }
        // The Time Machine look-up is made away from the window, so the queue starts a moment after the button (#542).
        queueStarting = true
        Task {
            // One question for every waiting job that now saves to the Time Machine drive and was never asked (D-342).
            await askTimeMachineForWaitingJobs()
            queueStarting = false
            // Looked at again: the waiting list may have changed while the question was open.
            guard !running, !pendingJobs.isEmpty else { return }
            // No `first` job means startRun drains `pendingJobs` from the front.
            startRun(script)
        }
    }

    /// Shared driver for both remux paths. Inputs: the worker script and optionally one job to run alone.
    /// Outputs: updates progress, the finished list, the status line, Dock badge and notifications; waits for the
    /// worker process of each job in turn, so only one worker runs at a time.
    /// Rules: a stopped job returns to the waiting list; a job stopped for unagreed details goes to the review list
    /// and the queue carries on; any other failure is counted and the queue carries on.
    /// Dispatch prepared jobs and reset per-job statistics at each transition.
    private func startRun(_ script: URL, alone: [QueuedRemux] = [], keepingLog: Bool = false) {
        // True when the whole waiting queue is being run (no jobs passed in).
        let includesWaiting = alone.isEmpty
        // The Joining tab's own "Join Clips": its progress, Stop and result belong to that tab.
        let aloneKind = alone.first?.jobKind
        let aloneJoin = aloneKind == .join
        // Clear any stop request left from an earlier run.
        clearStop()
        // Ask for notification permission up front so the finished notice can show.
        prepareNotifications()
        // Mark the app as busy.
        running = true
        // The job shown as running; nil until the loop picks one.
        activeJob = alone.first
        // Forget the previous run's summary line.
        queueResult = ""
        // Fresh progress counters; for a single job the waiting jobs are not counted.
        queueProgress = QueueRunProgress(includesWaitingJobs: includesWaiting)
        // Label above the progress bar.
        progressLabel = includesWaiting ? "Queue Progress" : aloneJoin ? "Join Progress" : "Remux Progress"
        // Folders written to by this run (for "Show in Finder").
        lastOutputFolders = []
        // Empty the Run Log, unless the checks of this very job are already in it.
        if !keepingLog { transcript = "" }
        // Forget an earlier "skip the catalogue for all files" answer.
        catalogSkipAll = false
        // Refresh the progress display and Dock tile.
        updateQueueProgress()
        // The loop awaits worker processes, so it runs in a Task and the UI stays responsive.
        Task {
            // Count of failed jobs, for the final summary.
            var failures = 0
            // Count of jobs stopped for the user to review details.
            var reviews = 0
            // Whether the user pressed Stop and the last job was actually cut short.
            var stopped = false
            // The jobs still to run alone, in order (empty for a queue run).
            var next = alone
            // Mirror it, so a job about to run counts as using its picture folder.
            aloneNext = next
            // How many jobs of this run have started, for the job's place in the queue.
            var startedCount = 0
            // What the person answered about a running backup when asked for a job run straight away (D-342).
            var timeMachineNowAnswer: TimeMachineAnswer? = nil
            // Continue while a single job remains or, in a queue run, jobs are waiting.
            while !next.isEmpty || (includesWaiting && !pendingJobs.isEmpty) {
                // Take the file's own jobs first, in order, then remove from the front of the waiting list.
                let job = next.isEmpty ? pendingJobs.removeFirst() : next.removeFirst()
                aloneNext = next
                // This job's place in the queue: the ones started so far plus the ones still waiting (queue runs only).
                startedCount += 1
                let place: (number: Int, of: Int)? = includesWaiting ? (startedCount, startedCount + pendingJobs.count) : nil
                // Record the job now running.
                activeJob = job
                // The Run Log is NOT cleared here: a banner of blank lines and rules separates this job from the one before (D-313).
                let jobNumber = startedCount
                let jobTotal = includesWaiting ? startedCount + pendingJobs.count : alone.count
                workerLogPath = nil
                // The last reason line belongs to the job before; forget it.
                lastFailedLine = nil
                let jobClock = Date()
                appendToTranscript(JobBanner.start(number: jobNumber, of: jobTotal, name: job.name, kind: job.kind, at: jobClock))
                // How the job ended, for the closing line.
                var outcome = JobBanner.Outcome.failed
                // Start time for elapsed and remaining estimates.
                jobStartedAt = .now
                // Fraction of this job done so far.
                jobFraction = 0
                // Clear the last job's statistics.
                jobStatistics = nil
                // Update progress for the new job.
                updateQueueProgress()
                // In a queue run the worker is called with --batch before the job's own arguments.
                let arguments = includesWaiting ? ["--batch"] + job.arguments : job.arguments
                // Details the worker refused to drop because they were not on the agreed list.
                var unagreedItems: [LossItem] = []
                // A join is looked at again just before it runs: its tools, and any Auro-3D choice against the files now.
                var problem: String? = nil
                if job.jobKind == .join, let setup = job.joinSetup {
                    if await checkTools(script) {
                        problem = await auroChoiceProblem(setup.clips, chosen: setup.auro, script: script)
                    } else {
                        problem = "Tool setup did not complete. See the Run Log."
                    }
                    // A queued join says again what was said when it was added.
                    if includesWaiting { for line in setup.notes { appendToTranscript(line + "\n") } }
                }
                // A job read back from the saved queue is checked again now: its files must be there and unchanged, and its
                // output name still free (D-315). A job that fails the check is not run.
                var recheckFailure: String? = nil
                if problem == nil, let record = job.savedRecord, let why = QueueRestore.recheck(record, facts: .live) {
                    recheckFailure = why
                    problem = why
                }
                // A disc save needs its tools set up first, as a join does.
                if problem == nil, job.jobKind == .discSave, !(await checkTools(script)) {
                    problem = "Tool setup did not complete. See the Run Log."
                }
                joinWarned = false
                // Time Machine (D-342): a backup running on the disk this job saves to is stopped only with permission.
                var stoppedBackup = false
                if !stopRequested && problem == nil {
                    let prepared = await prepareTimeMachine(for: job, answer: timeMachineNowAnswer, runNow: !includesWaiting)
                    stoppedBackup = prepared.stopped
                    if let asked = prepared.asked { timeMachineNowAnswer = asked }
                }
                // Run the worker; `stoppable` lets the Stop button end it. The statistics closure gets the worker's phase reports.
                var success = false
                // The drifts of a queued join held for the person's answer instead of asking while the queue waits (D-498).
                var heldDrift: [JoinSoundDrift.Item] = []
                if stopRequested {
                    // Stop was pressed before the worker started: nothing is started.
                    lastRunStopped = true
                } else if let problem {
                    lastRunStopped = false
                    appendToTranscript(problem + "\n")
                } else {
                    // The arguments of this attempt; a join stopped for sound drift the person has not agreed to is asked about once and run again (D-497).
                    var attempt = arguments
                    var askedAboutDrift = false
                    while true {
                    // The drifts the worker named for this attempt, if it stopped for them.
                    var driftItems: [JoinSoundDrift.Item] = []
                    success = await run(script, arguments: attempt, name: job.name, stoppable: true, statistics: {
                    // Keep the newest statistics for display.
                    self.jobStatistics = $0
                    // The phase is the step, so one that cannot be measured is named instead of hidden.
                    // Feed the phase name to the time estimator; the other fields are unknown here so they are nil.
                    self.estimator?.step(StepReport(step: $0.phase, kind: nil, inner: nil, bytes: nil, left: nil, later: nil),
                                         now: ProcessInfo.processInfo.systemUptime)
                // Collect the unagreed-details list sent by the worker.
                }, metadataEdits: job.workerEdits, unagreed: { unagreedItems = $0 }, driftToAgree: { driftItems = $0 }, jobPosition: place,
                protectUnchecked: job.protects, audio: job.frozenAudio) { fraction in
                    // Ignore progress values that are not finite numbers, or when progress tracking is gone.
                    guard fraction.isFinite, let progress = self.queueProgress else { return }
                    // Move forward only, capped at 1, so the bar never goes backwards.
                    self.queueProgress?.currentFraction = min(1, max(progress.currentFraction, fraction))
                    // Copy the fraction for the single-job display.
                    self.jobFraction = self.queueProgress?.currentFraction ?? 0
                    // Redraw the progress.
                    self.updateQueueProgress()
                }
                // Stopped only because drift above the limit was not agreed to: show the real figures once, and run again if the person agrees.
                guard !success, !askedAboutDrift, !stopRequested, job.jobKind == .join, !driftItems.isEmpty else { break }
                // A queued join never stops the queue at the question: it is held for review with its real figures and the queue goes on (D-498).
                if JoinSoundDrift.holdsForReview(queued: includesWaiting, offered: driftItems) { heldDrift = driftItems; break }
                askedAboutDrift = true
                // The same box the check shows (Return chooses MKV, never Join anyway).
                switch approveSoundDrift(driftItems) {
                case .joinAnyway:
                    // Exactly these figures are agreed; the worker still refuses a drift above them and the caps.
                    if let again = argumentsAgreeing(attempt, to: driftItems) {
                        attempt = again
                        appendToTranscript("You agreed to the sound drift above your limit; joining again.\n")
                        continue
                    }
                    appendToTranscript("The join could not be started again with your agreement. Nothing was saved.\n")
                case .chooseMKV:
                    appendToTranscript("Nothing was saved. Choose MKV as the format to keep the sound exact.\n")
                case .cancel:
                    appendToTranscript("Nothing was saved.\n")
                }
                break
                }
                }
                // Success: remember the output folder once and add a Done entry to the list.
                if success {
                    // Only add a folder that is not already there.
                    if !lastOutputFolders.contains(job.folder) { lastOutputFolders.append(job.folder) }
                    // Record the finished job with the name it was saved as.
                    finishedJobs.append(FinishedJob(name: job.name, state: .done, note: "Saved as " + job.outputName
                        + (job.jobKind == .join && joinWarned ? ". A start is not exact; see the Run Log." : "")))
                    // The Joining tab offers its own result.
                    if aloneJoin { joinedFile = job.folder.appendingPathComponent(job.outputName) }
                    outcome = .done
                // The user stopped it.
                } else if lastRunStopped, job.jobKind == .metadataSave || job.jobKind == .lookupTag, let savedPath = savedByWorker {
                    // The save was already in place when Stop arrived: the job is done and is not put back, because running
                    // it again would fail. The queue still stops.
                    stopped = true
                    outcome = .done
                    finishedJobs.append(FinishedJob(name: job.name, state: .done,
                                                    note: "Saved as \(URL(fileURLWithPath: savedPath).lastPathComponent); Stop came after it finished."))
                } else if lastRunStopped {
                    // Mark the whole run as stopped.
                    stopped = true
                    outcome = .stopped
                    // Record it as stopped, with a note that nothing was saved.
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped, note: aloneJoin
                        ? "Stopped. Nothing was saved. The clips are still in the Joining tab."
                        // A copy finished as Stop was pressed is kept by the worker, so nothing is claimed about that.
                        : job.jobKind == .metadataSave || job.jobKind == .lookupTag ? "Stopped. The job is waiting again. See the Run Log for anything already saved."
                        : "Stopped. Nothing was saved. The job is waiting again."))
                    // A stopped job returns to the waiting list (front of the queue) or to its single-job slot so it can be run again.
                    if includesWaiting { pendingJobs.insert(job, at: 0) } else { restore(job) }
                // Stopped by the worker because details were not on the agreed list.
                } else if !unagreedItems.isEmpty {
                    // Not a failure of the app or the file: the person is asked, and the queue goes on to the next job.
                    // Count it separately from failures.
                    reviews += 1
                    outcome = .stoppedForReview
                    // Keep the job and the items so the user can review them from the Stopped-for-review list.
                    stoppedReviews.append(StoppedReview(job: job, items: unagreedItems))
                    // Show it in the finished list as stopped.
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped,
                                                    note: "Stopped for details to review. Nothing was saved."))
                // A queued join held for its sound drift answer (D-498): nothing was saved, the figures are kept, the queue goes on.
                } else if !heldDrift.isEmpty {
                    reviews += 1
                    outcome = .stoppedForReview
                    stoppedReviews.append(StoppedReview(job: job, items: [], drift: heldDrift))
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped, note: JoinSoundDrift.heldNote))
                    appendToTranscript(JoinSoundDrift.heldNote + "\n")
                // Anything else counts as a failure.
                } else {
                    // Count the failure.
                    failures += 1
                    // Add a Failed entry that says why in one plain sentence, or points to the Run Log when the worker gave no reason.
                    let failedRow = FinishedJob(name: job.name, state: .failed,
                                                note: recheckFailure ?? FailureReason.sentence(fromLine: lastFailedLine))
                    finishedJobs.append(failedRow)
                    // Keep the job so the row can offer Put Back in Queue (D-378). A job that failed its re-check would
                    // only fail it again, so it is not offered.
                    if recheckFailure == nil { failedJobShelf.keep(job, forRow: failedRow.id) }
                    // The job made no file, so its output name is let go now: while a queue still runs, a put-back must not be
                    // refused as "another job has the name" (#560). Another waiting job that holds the same name keeps it.
                    if !pendingJobs.contains(where: { $0.destinationKey == job.destinationKey }) {
                        reservedDestinations.remove(job.destinationKey)
                    }
                }
                // A backup that macOS started again while the job ran is said, not stopped a second time.
                if stoppedBackup { await noteTimeMachineAtJobEnd() }
                // The closing line of this job's banner.
                appendToTranscript(JobBanner.finish(number: jobNumber, of: jobTotal, outcome: outcome,
                                                    seconds: Date().timeIntervalSince(jobClock), logPath: workerLogPath))
                // No job is running now.
                activeJob = nil
                // A job that finished and saved no longer needs its chapter pictures; they are let go unless an edit or another job still uses them (#553 item 1, #558 item 6).
                // A failed, stopped or review job keeps them, because it can be put back or run again.
                if outcome == .done { releaseChapterFolder(at: job.pictureFolder) }
                // Clear the job timer.
                jobStartedAt = nil
                // Clear the statistics.
                jobStatistics = nil
                // A stopped job did not complete, so it is not counted.
                if !stopped {
                    // Count the finished job.
                    queueProgress?.completed += 1
                    // Remember the source size so later time estimates use real throughput.
                    queueProgress?.finishedSizes.append(jobSize(job))
                }
                // Reset the per-job fraction.
                queueProgress?.currentFraction = 0
                // Update the display.
                updateQueueProgress()
                // If the user pressed Stop, leave the loop; the remaining jobs stay waiting.
                if stopRequested { break }
            }
            // Jobs of a single file's run that never started (after a stop): their reserved names are let go and the file
            // goes back in the list, so nothing silently disappears.
            aloneNext = []
            for job in next {
                reservedDestinations.remove(job.destinationKey)
                restore(job)
            }
            // How many jobs were processed.
            let count = queueProgress?.completed ?? 0
            // Remove the Dock tile badge now the run is over.
            NSApplication.shared.dockTile.badgeLabel = nil
            // Queue run summary.
            if includesWaiting {
                // Build the final text from counts of done, failed and held-for-review jobs.
                queueResult = LossNotice.queueResult(count: count, failures: failures, reviews: reviews)
                // If stopped, say how many jobs are still waiting and how many failed.
                if stopRequested {
                    // Different first sentence depending on whether the current job was cut short.
                    queueResult = (stopped ? "Queue stopped." : "The last job was not cut short. Queue stopped.")
                        + " \(pendingJobs.count) \(pendingJobs.count == 1 ? "job" : "jobs") waiting."
                        + (failures > 0 ? " \(failures) failed." : "")
                }
                // Show the summary in the status line.
                status = queueResult
            // "Join Clips", run alone from its tab.
            } else if aloneJoin {
                let format = joinSetupFormat(alone)
                status = stopped ? "Joining stopped. Nothing was saved."
                    : reviews > 0 ? "Joining stopped for details to review. Nothing was saved. Use Stopped for review "
                        + "in the Queue tab to run it again."
                    : failures > 0 ? "Joining failed. See the Run Log."
                    : joinWarned ? "Joined \(format) is ready, but a start is not exact. See the Run Log."
                    : "Joined \(format) is ready."
            // A single job that was stopped.
            } else if stopped {
                // Reassure the user: nothing was saved.
                status = "Remux stopped. Nothing was saved."
            // A single job that was not stopped: choose between review, failure or success text.
            } else {
                // Review text explains where the file went and how to run it again.
                status = reviews > 0 ? "Remux stopped for details to review. Nothing was saved. The file has left the list: "
                    + "use Stopped for review to run it again, or add it again to choose another format."
                    : failures > 0 ? "Remux failed. See the Run Log." : "Remux finished."
            }
            // Stopped: reset the progress bar.
            if stopped { progressValue = 0 }
            // The user is at the app when they press Stop.
            // Notify only when the run was not stopped by the user.
            if !stopped {
                if aloneJoin {
                    announce(failures == 0 && reviews == 0 ? "Join finished" : "Join failed", alone[0].name)
                } else {
                    announce(includesWaiting ? "Queue finished" : "MeedyaMuxer", status)
                }
            }
            // Summary value handed to finishQueue.
            let finished = QueueOutcome(processed: count, failures: failures, reviews: reviews, stopped: stopped || stopRequested)
            // End the Live Activity with a last card that says how the run ended (D-440, #599). The counts are the ones the finish
            // action uses; "stopped" follows the status line above, where a single job that finished despite Stop counts as finished.
            LiveActivityBridge.shared.finish(succeeded: finished.succeeded, failures: finished.failures, reviews: finished.reviews,
                                             stopped: includesWaiting ? finished.stopped : stopped)
            // Clear stop flags.
            clearStop()
            // Remove the progress model.
            queueProgress = nil
            // Recompute which output names the waiting jobs still hold.
            reservedDestinations = Set(pendingJobs.map(\.destinationKey))
            // The Joining tab is free again.
            if aloneJoin {
                joiningName = nil
                joining = false
            }
            // Not busy any more.
            running = false
            // Only after the whole queue, never from a single remux or a stopped run.
            // Allow finishQueue to run its after-queue action.
            if includesWaiting { await finishQueue(finished) }
        }
    }

    /// The format of a join run alone, for its status line.
    private func joinSetupFormat(_ jobs: [QueuedRemux]) -> String { jobs.first?.joinSetup?.format.uppercased() ?? "file" }

    /// The environment every worker process gets: this app's, plus the worker's switches. `protectUnchecked` is the value a
    /// queued job froze when it was added; nil reads the setting now.
    private func workerEnvironment(protectUnchecked: Bool?, audio: FrozenAudio? = nil) -> [String: String] {
        // Start from the app's environment and add the worker's switches.
        var environment = FFmpegChoiceSetting.workerBase()
        // AAC encoder chosen in Settings, defaulting to the fdk-aac library.
        environment["MEEDYA_AAC_ENCODER"] = UserDefaults.standard.string(forKey: AudioSettings.encoderKey)
            ?? "libfdk_aac"
        // Quality level for fdk variable bitrate.
        let vbrMode = UserDefaults.standard.integer(forKey: AudioSettings.vbrKey)
        // Only 1 to 5 are valid; anything else falls back to 3.
        environment["MEEDYA_FDK_VBR"] = String((1...5).contains(vbrMode) ? vbrMode : 3)
        // Default names for tracks.
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        // Which closed-caption formats are on by default, as a comma-separated list.
        environment["MEEDYA_CEA_DEFAULTS"] = SubtitleDefaults.captionFormats.map(String.init).joined(separator: ",")
        // App version text, for logs and tags the worker writes.
        environment["MEEDYA_APP_VERSION"] = appVersionDetail
        // Whether Auro-3D tracks that could not be examined are kept as they are.
        // A queued job passes the value it froze when it was added; everything else reads the setting now.
        environment["MEEDYA_PROTECT_UNCHECKED_AURO"] = (protectUnchecked ?? AudioSettings.protectsUnchecked) ? "1" : "0"
        // Whether MP4 output is arranged for web streaming (moov box first).
        environment["MEEDYA_WEB_OPTIMISED"] = RemuxSettings.makesWebOptimised ? "1" : "0"
        // The second-eye check switch (D-298): "1" on, "0" off.
        environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
        // The picture-subtitle cleanup switch (D-300 step 3): "1" on, "0" off. The main job is the one that reads picture subtitles.
        environment[OcrCleanupSetting.environmentKey] = OcrCleanupSetting.isOn ? "1" : "0"
        // The sing-along text switches (D-447): brighten the colours, and make the text for MKV files.
        environment[SingAlongBrightenSetting.environmentKey] = SingAlongBrightenSetting.isOn ? "1" : "0"
        environment[SingAlongTextSetting.environmentKey] = SingAlongTextSetting.isOn ? "1" : "0"
        // Whether to note the picture-area signals of the finished video in its .meedyameta file (D-463): "1" on, "0" off.
        environment[DisplaySignalsSetting.environmentKey] = DisplaySignalsSetting.isOn ? "1" : "0"
        // Whether to hide the black bars for the whole film in the new file (D-465): "1" on, "0" off.
        environment[HideBarsSetting.environmentKey] = HideBarsSetting.isOn ? "1" : "0"
        // Whether to add Dolby Vision Level 5 picture-area data to video that already has Dolby Vision (D-466): "1" on, "0" off.
        environment[DolbyVisionLevel5Setting.environmentKey] = DolbyVisionLevel5Setting.isOn ? "1" : "0"
        // Whether to add picture-shape flags (AFD) to H.264 and HEVC video (D-467): "1" on, "0" off.
        environment[PictureShapeFlagsSetting.environmentKey] = PictureShapeFlagsSetting.isOn ? "1" : "0"
        // Add the picture settings; the closure keeps the new value if a key repeats.
        environment.merge(PictureSettings.environment) { _, new in new }
        // The two IAMF choices from Settings, Audio (D-309).
        environment.merge(AudioSettings.iamfEnvironment) { _, new in new }
        // A queued job's Opus quality and AAC encoder and quality are the ones it kept when it was added (D-400).
        if let audio { environment.merge(audio.environment) { _, new in new } }
        return environment
    }

    /// Runs the Python worker once and reports whether it succeeded. Inputs: the worker script, its arguments, a
    /// display name for the log, a flag allowing Stop, and optional callbacks for statistics, metadata, join checks
    /// and unagreed details; `update` receives progress fractions (0 to 1). Output: true when the worker exited 0.
    /// Side effects: starts /usr/bin/python3, sends settings (including catalogue keys from the Keychain) down a
    /// pipe, not on the command line, so they stay out of process listings; reads output lines concurrently and
    /// writes them to the Run Log. Errors: any thrown error is written to the log with the stage it happened in.
    /// Start the Python worker, pass credentials through a pipe and parse structured results separately from log output.
    private func run(_ script: URL, arguments: [String], name: String, stoppable: Bool = false,
                     statistics: ((JobStatistics) -> Void)? = nil,
                     metadata: ((MetadataDocument) -> Void)? = nil, metadataEdits: String? = nil,
                     joinCheck: ((JoinCheck) -> Void)? = nil,
                     unagreed: (([LossItem]) -> Void)? = nil,
                     driftToAgree: (([JoinSoundDrift.Item]) -> Void)? = nil,
                     jobPosition: (number: Int, of: Int)? = nil,
                     protectUnchecked: Bool? = nil,
                     audio: FrozenAudio? = nil,
                     update: (Double) -> Void) async -> Bool {
        // The worker is told this copy's number, launch ID and whether another copy is open (D-326).
        ThisCopy.exportEnvironment()
        // Process is Foundation's way to launch a child program.
        let worker = Process()
        // One pipe carries both standard output and error, so lines arrive in order.
        let pipe = Pipe()
        // The worker is run with the system Python.
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // Flags: -B no .pyc files, -u unbuffered output so progress arrives at once, -X faulthandler prints a
        // traceback on a crash, then the script, then --settings-input (read settings from stdin), then the job arguments.
        worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, "--settings-input"] + arguments
        // A second pipe feeds the settings to the worker's standard input.
        let settingsPipe = Pipe()
        // The environment the worker gets: this app's, plus the worker's switches (also used by checks made beside a queue).
        worker.environment = workerEnvironment(protectUnchecked: protectUnchecked, audio: audio)
        // Run from the worker's own folder so relative imports work.
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        // The settings pipe is the worker's standard input.
        worker.standardInput = settingsPipe
        // Output goes to the pipe.
        worker.standardOutput = pipe
        // Errors too.
        worker.standardError = pipe
        // Set when the worker reports unagreed details; only the first list counts.
        var sawUnagreed = false
        // Set when the worker reports sound drift that needs the person's agreement; only the first list counts.
        var sawDrift = false
        // A new run has saved nothing yet.
        savedByWorker = nil
        // Files whose catalogue lookup is held for review during this job.
        var heldByThisJob: [HeldLookup] = []
        // Create a time estimator that learns from past runs stored in UserDefaults.
        estimator = ProgressEstimator(now: ProcessInfo.processInfo.systemUptime, store: UserDefaults.standard)
        // Save what the estimator learned, whichever way this function exits.
        defer { estimator?.save(to: UserDefaults.standard) }
        // Only a stopped-job line that carries this token is the worker's (R9); a file's own text cannot know it.
        // A random token created fresh for this run, sent to the worker as part of its settings.
        let runToken = UUID().uuidString
        // The last part of the worker's output, kept for error reports.
        var workerOutput = ""
        // Text naming the step in progress, used in the error message if something throws.
        var stage = "Launching the worker"
        // Everything below can throw; the catch at the end logs and returns false.
        do {
            // The settings sent to the worker; credential fields start empty.
            var workerSettings = ["key": "", "pin": ""]
            // Catalog keys are read only for work that can look something up, to avoid needless Keychain prompts.
            // Only fetch keys when these arguments can use them.
            if CatalogNeed.applies(to: arguments) {
                // Separate do-block so a failure here does not prevent the TMDB lookup.
                do {
                    // Load the TheTVDB key and PIN from the Keychain.
                    let credentials = try TVDBCredentials.load()
                    // Put the key in the settings.
                    workerSettings["key"] = credentials.key
                    // Put the PIN in the settings.
                    workerSettings["pin"] = credentials.pin
                // A failure is logged and the job continues without TheTVDB.
                } catch {
                    // WorkerDiagnostics builds a log line from the step and the reason.
                    transcript.append(WorkerDiagnostics.record("Reading TheTVDB settings from Keychain",
                                                                reason: WorkerDiagnostics.reason(error)) + "\n")
                }
                do {
                    // Load the TMDB key the same way.
                    workerSettings["tmdb"] = try TVDBCredentials.load(account: "TMDB").key
                } catch {
                    // Log a failure and carry on.
                    transcript.append(WorkerDiagnostics.record("Reading TMDB settings from Keychain",
                                                                reason: WorkerDiagnostics.reason(error)) + "\n")
                }
                // Folder containing the IMDb datasets, if one is set.
                workerSettings["imdbDirectory"] = UserDefaults.standard.string(forKey: "imdbDatasetDirectory") ?? ""
            }
            // The lookup may ask which entry a file is, so the answers come back on this same pipe (D-305).
            let asksInApp = CatalogNeed.asksInApp(arguments: arguments)
            // The worker keeps its input open for answers only when told so.
            if asksInApp { workerSettings["answers"] = "app" }
            // Metadata edits, sent as one JSON text (nil is allowed and means none).
            workerSettings["metadataEdits"] = metadataEdits
            // The IAMF choices from Settings, Audio (D-309): how the sound is stored, and whether Atmos/DTS:X speaker mixes are allowed.
            workerSettings["iamfCoding"] = AudioSettings.iamfCoding
            workerSettings["iamfApproximate"] = AudioSettings.iamfApproximateAllowed ? "1" : "0"
            // The run token the worker must echo back on its special lines.
            workerSettings["runToken"] = runToken
            // Where this job sits in the queue ("file 3 of 7"), as JSON text like [3, 7]; the worker names it in catalogue
            // questions (#433). Left out for a single job, which has no place in a queue.
            workerSettings["jobName"] = name
            if let place = jobPosition, place.number >= 1, place.of >= place.number {
                workerSettings["jobPosition"] = "[\(place.number), \(place.of)]"
            }
            // Not secret, so sent with every job: how lookups run, and what to do when unsure (no show is remembered between files, D-230).
            // A JSON text of the catalogue choices; skipAll applies the answer already given this run.
            workerSettings["catalogs"] = jsonString(CatalogChoices.workerPayload(in: UserDefaults.standard,
                                                                                  skipAll: catalogSkipAll))
            // The Advanced workflow is opened on a bare file path. Give it what the list showed about that file.
            // One argument that is not a flag means a single file path.
            if arguments.count == 1, !arguments[0].hasPrefix("--") {
                // Make a URL from the path to compare it with the list.
                let file = URL(fileURLWithPath: arguments[0])
                // Find the file in the list of sources.
                if let source = sources.first(where: { $0.path == file.path }) {
                    // What the list showed about the Auro-3D tracks of this file.
                    workerSettings["auroShown"] = jsonString([
                        // Detected and unchecked track numbers, sorted for stable output.
                        "detected": auroDetected(source).sorted(), "unchecked": auroNotChecked(source).sorted(),
                        // Whether the file was never examined.
                        "unexamined": auroUnchecked.contains(source)])
                }
            }
            // Encode the settings as JSON data.
            let settings = try JSONEncoder().encode(workerSettings)
            // A stop may have been pressed while the settings were being prepared.
            if stoppable {
                // Record whether this run was stopped before starting.
                lastRunStopped = stopRequested
                // Do not start the worker at all.
                if stopRequested { return false }
            }
            // Start the process; throws if python cannot be launched.
            try worker.run()
            // Keep a handle so the Stop button can end this worker.
            if stoppable { stoppableWorker = worker }
            // When this function exits, drop the handle if it is still ours.
            defer { if stoppableWorker === worker { stoppableWorker = nil } }
            // Stage name used if the next step throws.
            stage = "Sending app settings to the worker"
            // Close the app's copy of the write end of the output pipe so reading ends when the worker exits.
            try? pipe.fileHandleForWriting.close()
            // The app writes settings only. Closing its read end lets worker exit produce a broken pipe if needed.
            // Close the app's copy of the settings pipe's read end.
            try? settingsPipe.fileHandleForReading.close()
            // The write end of the worker's input.
            let input = settingsPipe.fileHandleForWriting
            // A write to a worker that has died must fail with an error, not end the app with a broken-pipe signal.
            _ = fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)
            // Closed once only, by whichever comes first: right after the settings, or the end of this run.
            var inputClosed = false
            // The input is closed on every way out of run(), and the question and its answer channel are forgotten.
            defer {
                // Skip anything waiting and forget this run's question.
                endCatalogChannel(token: runToken)
                // Close the worker's input if it is still open.
                if !inputClosed { try? input.close() }
            }
            // The first line of input is the settings, ending in a newline so the worker can tell where it stops.
            try input.write(contentsOf: settings + Data("\n".utf8))
            // The worker reads until it sees the end of input, unless answers are to follow on the same pipe.
            if asksInApp {
                // Keep the input open for the answers (D-305) and note whose channel it is.
                catalogAnswerHandle = input
                catalogAsk.begin(token: runToken)
            } else {
                // No answers: close at once, as before.
                inputClosed = true
                try? input.close()
            }
            // Stage name for the reading part.
            stage = "Reading worker output"
            // them cannot freeze it or grow without limit (#310). Everything the app acts on still arrives, in order.
            // The worker's lines are read away from the window and handed over a few times a second, so that a flood of
            // them cannot freeze it or grow without limit (#310). Everything the app acts on still arrives, in order.
            // A collector shared between the reader task and this loop.
            let batcher = OutputBatcher()
            // Detached task reads off the main actor, at user-initiated priority.
            let reading = Task.detached(priority: .userInitiated) {
                do {
                    // Read the pipe line by line, adding each to the collector.
                    for try await line in pipe.fileHandleForReading.bytes.lines { batcher.add(line) }
                    // End of input: mark the collector finished.
                    batcher.finish()
                } catch {
                    // A read error: finish and record the error.
                    batcher.finish(error)
                }
            }
            // Stop the reader if this function exits early.
            defer { reading.cancel() }
            // Local function that acts on one line of worker output.
            func handle(_ line: String) throws {
                // Progress lines look like MEEDYA_PROGRESS=0.42; dropFirst(16) skips the 16-character prefix.
                if line.hasPrefix("MEEDYA_PROGRESS="), let fraction = Double(line.dropFirst(16)) {
                    // Feed the estimator.
                    estimator?.progress(fraction, now: ProcessInfo.processInfo.systemUptime)
                    // Tell the caller.
                    update(fraction)
                // A step report, sent as JSON after MEEDYA_STEP=.
                } else if line.hasPrefix("MEEDYA_STEP=") {
                    // Decode if valid; a bad line is ignored.
                    if let report = try? JSONDecoder().decode(StepReport.self,
                                                              from: Data(line.dropFirst("MEEDYA_STEP=".count).utf8)) {
                        // Update the estimator with the step.
                        estimator?.step(report, now: ProcessInfo.processInfo.systemUptime)
                    }
                // Statistics, JSON after MEEDYA_STATISTICS=.
                } else if line.hasPrefix("MEEDYA_STATISTICS=") {
                    // Only if the caller asked for statistics and the JSON decodes.
                    if let statistics, let value = try? JSONDecoder().decode(
                        JobStatistics.self, from: Data(line.dropFirst("MEEDYA_STATISTICS=".count).utf8)
                    ) {
                        // Hand it to the caller.
                        statistics(value)
                    }
                // A metadata save is in place; only this run's token counts, so a file's own text cannot forge it.
                } else if line.hasPrefix("MEEDYA_SAVED=\(runToken):") {
                    // Keep the path for the queue loop.
                    savedByWorker = String(line.dropFirst("MEEDYA_SAVED=\(runToken):".count))
                // Stopped-job line without this run's token: not the worker's, so it is ignored (and said so).
                } else if line.hasPrefix("MEEDYA_UNAGREED_LOSSES=") && !line.hasPrefix("MEEDYA_UNAGREED_LOSSES=\(runToken):") {
                    // No token: this is text from a file's own tags or names, not the worker's list.
                    // Say so in the Run Log.
                    appendToTranscript("A line that looked like a stopped-job line was ignored.\n")
                // Stopped-job line with the right token.
                } else if line.hasPrefix("MEEDYA_UNAGREED_LOSSES=") {
                    // agreed list. The list is for the review; the worker's own message follows in the log.
                    // The worker stopped after the copy, with nothing saved, because of details that were not on the
                    // agreed list. The list is for the review; the worker's own message follows in the log.
                    // Already received one list.
                    if sawUnagreed {
                        // Only the first list counts. A later line is text a file's tags put into the output.
                        // Say so in the Run Log.
                        appendToTranscript("A later stopped-job line was ignored.\n")
                    // Parse the list; the token is checked inside.
                    } else if let found = LossNotice.parseUnagreed(line, token: runToken) {
                        // Remember that the list arrived.
                        sawUnagreed = true
                        // Hand the list to the caller.
                        unagreed?(found)
                    // The list could not be parsed.
                    } else {
                        // Tell the user.
                        appendToTranscript("A detail was not on the agreed list, but the worker's list could not be read.\n")
                    }
                // A join stopped for sound drift the person has not agreed to, with the real figures (D-497). Only this run's token counts.
                } else if line.hasPrefix("MEEDYA_DRIFT_AGREEMENT=") {
                    // The first well-formed list counts; anything else is text from a file.
                    if !sawDrift, let found = JoinSoundDrift.parseAgreement(line, token: runToken) {
                        // Remember that it arrived.
                        sawDrift = true
                        // Hand the figures to the caller.
                        driftToAgree?(found)
                    // Not the worker's.
                    } else {
                        // Say so in the Run Log.
                        appendToTranscript("A line that looked like a sound drift question was ignored.\n")
                    }
                // A question from the lookup (D-305). With a wrong token it is text from a file, so it is ignored (and said so).
                } else if line.hasPrefix("MEEDYA_CATALOG_QUESTION=") || line.hasPrefix("MEEDYA_CATALOG_QUESTION_END=") {
                    // Was one open?
                    let wasOpen = catalogAsk.question != nil
                    // A new question for this run.
                    if let question = CatalogQuestion.parse(line: line, token: runToken), catalogAnswerHandle != nil {
                        // Show it, unless it is an old one.
                        let arrival = catalogAsk.receive(question)
                        // Status line and attention.
                        catalogQuestionChanged(wasOpen: wasOpen, arrival: arrival)
                    // The end of a file's lookup.
                    } else if let finished = CatalogQuestion.parseEnd(line: line, token: runToken) {
                        // Close the sheet.
                        catalogAsk.end(id: finished)
                        // Status line.
                        catalogQuestionChanged(wasOpen: wasOpen)
                    // This run's question that could not be read: skip it, so the worker does not wait for ever.
                    } else if catalogAnswerHandle != nil,
                              let unreadable = CatalogQuestion.unreadableQuestionID(line: line, token: runToken),
                              let skip = CatalogAnswer.skip.line(questionID: unreadable) {
                        // Tell the worker to move on.
                        sendCatalogLine(skip)
                        // Say so.
                        appendToTranscript("A catalog question could not be read, so it was skipped.\n")
                    // Neither: not the worker's.
                    } else {
                        // Say so.
                        appendToTranscript("A line that looked like a catalog message was ignored.\n")
                    }
                // Catalogue lines: remember choice, hold a file for review, or skip all.
                } else if line.hasPrefix("MEEDYA_REMEMBER_CATALOGS=") || line.hasPrefix("MEEDYA_CATALOG_REVIEW=")
                            || line.hasPrefix("MEEDYA_CATALOG_SKIP_ALL=") {
                    // Each of these carries this run's token. Without it the line is text from a file, and is ignored.
                    // A remembered choice is saved in Settings.
                    if CatalogChoices.remember(line: line, token: runToken, in: UserDefaults.standard) {
                        // Say so.
                        appendToTranscript("Catalog choice saved in Settings: lookups now run automatically.\n")
                    // A file held for review.
                    } else if let held = CatalogChoices.held(from: line, token: runToken) {
                        // Keep it for this job; it is added to the app list only if the job finishes.
                        heldByThisJob.append(held)
                    // "Skip catalogues for all remaining files".
                    } else if CatalogChoices.skipAll(line: line, token: runToken) {
                        // Remember for the rest of this run.
                        catalogSkipAll = true
                    // Anything else is ignored.
                    } else {
                        // Say so.
                        appendToTranscript("A line that looked like a catalog message was ignored.\n")
                    }
                // Leftover temporary files reported by the worker.
                } else if line.hasPrefix("MEEDYA_LEFTOVERS=") {
                    // Record them for the cleanup review.
                    noteLeftovers(line)
                // A join warning (a start that is not exact).
                } else if line.hasPrefix("MEEDYA_JOIN_WARNING=") {
                    // Remember for the final status.
                    joinWarned = true
                // The comparison result of a join check.
                } else if line.hasPrefix("MEEDYA_JOIN_CHECK=") {
                    // Only if the caller wants it.
                    if let joinCheck {
                        // Decode the JSON after the prefix and pass it on; a decoding error is thrown to the outer catch.
                        joinCheck(try JSONDecoder().decode(
                            JoinCheck.self, from: Data(line.dropFirst("MEEDYA_JOIN_CHECK=".count).utf8)
                        ))
                    }
                // A metadata document, JSON after MEEDYA_METADATA=.
                } else if line.hasPrefix("MEEDYA_METADATA=") {
                    // Only if the caller wants it.
                    if let metadata {
                        // Decode and pass on.
                        metadata(try JSONDecoder().decode(
                            MetadataDocument.self, from: Data(line.dropFirst("MEEDYA_METADATA=".count).utf8)
                        ))
                    }
                // Every other line is ordinary output.
                } else {
                    // Add to the kept tail used in error reports.
                    workerOutput.append(line + "\n")
                    // Keep the tail within 60,000 bytes by trimming to the last 32,000 characters.
                    if workerOutput.utf8.count > 60_000 { workerOutput = String(workerOutput.suffix(32_000)) }
                    // Remember the worker's own log file, so the job's closing banner can name it.
                    if line.hasPrefix("Run log: ") { workerLogPath = String(line.dropFirst("Run log: ".count)) }
                    // Remember the worker's final failure line, "<step> failed: <ErrorType>: <reason>", which says why a job
                    // failed. Harmless lines that also say "failed:" (a catalog lookup warning) are not the reason.
                    if FailureReason.isFinalFailureLine(line) { lastFailedLine = line }
                    // Show in the Run Log.
                    appendToTranscript(line + "\n")
                    // A metadata warning in the output.
                    if line.hasPrefix("Metadata warning: "), !NSApplication.shared.isActive {
                        // Bounce the Dock icon once if the app is not in front.
                        NSApplication.shared.requestUserAttention(.informationalRequest)
                    }
                }
            }
            // Main loop: wake about every 0.12 seconds, take what the reader collected and handle it.
            while true {
                // Sleep 120 ms; throws if the task is cancelled.
                try await Task.sleep(nanoseconds: 120_000_000)
                // Whether the reader has finished (checked before draining so nothing is missed).
                let finished = batcher.isFinished
                // Take what is ready; force it when the reader is done so the last lines are not held back.
                if let batch = batcher.drain(now: ProcessInfo.processInfo.systemUptime, force: finished) {
                    // Tell the estimator the worker is still alive.
                    if batch.alive { estimator?.alive(now: ProcessInfo.processInfo.systemUptime) }
                    // Handle each line in order.
                    for line in batch.lines { try handle(line) }
                    // Some lines were dropped from the window; tell the user they are in the log file.
                    if batch.dropped > 0 { appendToTranscript("(\(batch.dropped) lines are in the Run Log file only.)\n") }
                    // Latest step, statistics and progress lines are sent last, so the display shows the newest values.
                    for line in [batch.step, batch.statistics, batch.progress] { if let line { try handle(line) } }
                }
                // Stop when the reader is finished.
                if finished { break }
            }
            // If the reader failed, throw so the catch below deals with it.
            if let failure = batcher.failure { throw failure }
            // Wait for the process to end.
            worker.waitUntilExit()
            // Close the read end.
            try? pipe.fileHandleForReading.close()
            // Only a job that finished adds to the list of files held for review.
            // Exit status 0 means success; the guard takes the else path then and returns true.
            guard worker.terminationStatus != 0 else { heldLookups.append(contentsOf: heldByThisJob); return true }
            // A queued look-up held for review ends with a failed row on purpose (nothing is saved), yet the file
            // must still be listed under Needs review, as the row's message and the guide say.
            if arguments.first == "--metadata-lookup" { heldLookups.append(contentsOf: heldByThisJob) }
            // Status 130 is the worker's own "stopped". Signal 15 means it ended before it could listen.
            // Only if Stop was allowed for this run.
            if stoppable {
                // Work out whether this exit was the requested stop.
                lastRunStopped = stopRequested && (worker.terminationReason == .exit
                    ? worker.terminationStatus == 130 : worker.terminationStatus == SIGTERM)
                // If it was a stop, say so and return false (not a failure).
                if lastRunStopped {
                    transcript.append("Stopped by you.\n")
                    return false
                }
            }
            // A worker ended by a signal (killed) never printed its own final line, so any earlier line is not its reason.
            if worker.terminationReason == .uncaughtSignal {
                lastFailedLine = "The job failed: The helper program was ended before it finished."
            }
            // A real failure: write a diagnostic with the exit reason and the last output.
            transcript.append(WorkerDiagnostics.record("Processing \(name)",
                                                        reason: WorkerDiagnostics.termination(worker),
                                                        output: workerOutput) + "\n")
            // Failure.
            return false
        // Any thrown error ends up here.
        } catch {
            // full pipe for ever and no other job starts while it is still working.
            // Reading may have given up while the worker still writes. Read the rest, so that it cannot wait on a
            // full pipe for ever and no other job starts while it is still working.
            // Only if the process is still going.
            if worker.isRunning {
                // Wait in a detached task so the main actor is not blocked.
                await Task.detached {
                    // Read and discard in 64 KiB blocks until the pipe ends.
                    while let block = try? pipe.fileHandleForReading.read(upToCount: 65_536), !block.isEmpty {}
                    // Then wait for the process to exit.
                    worker.waitUntilExit()
                }.value
            }
            // Close the read end.
            try? pipe.fileHandleForReading.close()
            // If the user stopped it, the failure is not an error.
            if stoppable && lastRunStopped { return false }
            // Log which stage failed and why.
            transcript.append(WorkerDiagnostics.record("\(stage) for \(name)",
                                                        reason: WorkerDiagnostics.reason(error),
                                                        output: workerOutput) + "\n")
            // Failure.
            return false
        }
    }
}

/// This class is the macOS alert (NSAlert) side of the install-or-move offer. The decisions live in InstallFlow and
/// InstallPlace, which can be tested without a window; this class only asks the questions and passes the answers back.
/// It conforms to InstallQuestions so InstallFlow can call it without knowing about AppKit.
/// The questions of the move into the MeedyaSuite folder in Applications, as alerts (D-140), and what follows them.
@MainActor
final class InstallAlerts: InstallQuestions {
    /// Inputs: `asked` is true when the person chose it (Settings) and false at launch; `known` is a place already worked
    /// out away from the main thread. Side effects: may show alerts, copy or move the app, open the new copy and quit this
    /// one. Nothing is moved while a job or editor holds unsaved work (installMoveBlocker).
    /// Run the offer for this running app: at launch (`asked` false) or from Settings. Nothing is moved while the app
    /// holds any work; when the move is made, the moved copy is opened and this one quits.
    static func offerMove(asked: Bool, place known: InstallPlace.Where? = nil) {
        // The app's own location and the Applications folder it might move into.
        let bundle = Bundle.main.bundleURL, applications = InstallPlace.applications
        // Use the supplied place, or work it out now (this checks the app's signature, so it can be slow).
        let place = known ?? InstallPlace.place(of: bundle, applications: applications, system: .live)
        // A non-nil reason means moving now would lose work (for example a running job).
        if let busy = Workflow.shared.installMoveBlocker {
            // At launch (asked false) the app must not interrupt, so it takes the quiet path below.
            guard asked else {
                // Said in the window instead of passing silently, and asked again when the person chooses.
                // Whether the person chose "Don't ask again" earlier.
                let declined = UserDefaults.standard.bool(forKey: InstallPlace.declinedKey)
                // Only remember to offer later in places where an offer makes sense.
                if !declined && [.applications, .copyFrom, .moveFrom].contains(place) {
                    // The main window shows the offer later, when the work is finished.
                    Workflow.shared.pendingInstallOffer = true
                }
                // Quiet exit: nothing is shown at launch.
                return
            }
            // Asked on purpose from Settings: bring the app forward so the alert is seen.
            bringToFront()
            // A plain alert that explains why the move cannot happen now.
            let alert = NSAlert()
            // Alert title.
            alert.messageText = "MeedyaMuxer cannot move itself just now"
            // Body text: names the cost (quit and reopen) and gives the reason held in `busy`.
            alert.informativeText = "Moving means quitting and opening again, and \(busy). Finish or clear that, or quit and "
                + "open MeedyaMuxer again, then try from Settings. Nothing was changed."
            // Show the alert with its single default OK button.
            alert.runModal()
            // Nothing was changed, so leave.
            return
        }
        // No work is in the way, so clear the pending-offer flag.
        Workflow.shared.pendingInstallOffer = false
        // Only when running from a disk image: find the disk to eject afterwards (nil otherwise).
        let eject = place == .copyFrom ? InstallPlace.ejectCandidate(
            bundle: bundle, mountedFrom: InstallPlace.mountedFrom(bundle),
            volumes: URL(fileURLWithPath: "/Volumes", isDirectory: true), isDiskImage: InstallPlace.isDiskImage) : nil
        // Run the whole flow (questions, copy, trashing an older copy) and get an outcome.
        let outcome = InstallFlow.run(bundle: bundle, applications: applications, asked: asked, store: UserDefaults.standard,
                                      system: .live, questions: InstallAlerts(), eject: eject)
        // If there is a copy to open, open it and quit this one.
        if let copy = outcome.open { openAndQuit(copy, moved: outcome.moved, environment: outcome.environment) }
    }

    /// At launch: decides between the ordinary offer and the follow-up for a copy that an install has just opened.
    /// Reads the environment the installing copy set, so the new copy knows it was installed and from where.
    /// At launch: the ordinary offer, or, for a copy that an install has just opened, what is left to do.
    static func atLaunch() {
        // Inspect the app's folder and environment to see whether this launch is an arrival after an install.
        switch InstallPlace.arrival(bundle: Bundle.main.bundleURL, environment: ProcessInfo.processInfo.environment) {
        // An ordinary launch.
        case .none:
            // "Don't ask again" is checked first, and the place (which checks the signature of the whole app) is worked
            // out away from the window.
            // Stop at once if the person said not to ask again.
            guard !UserDefaults.standard.bool(forKey: InstallPlace.declinedKey) else { return }
            // Work out the place on a background thread so launching stays quick.
            Task.detached(priority: .utility) {
                // This may check the signature of the whole app, which takes time.
                let place = InstallPlace.place(of: Bundle.main.bundleURL, applications: InstallPlace.applications, system: .live)
                // Hop back to the main actor to show the alert.
                await MainActor.run { offerMove(asked: false, place: place) }
            }
        // This copy was just installed and opened by the installer.
        case .installed(let eject):
            // Offer to trash other MeedyaMuxer copies left in Applications.
            InstallFlow.askAboutOtherCopies(here: Bundle.main.bundleURL, applications: InstallPlace.applications,
                                            ignoringKept: false, store: UserDefaults.standard, system: .live,
                                            questions: InstallAlerts())
            // If the install came from a disk image, eject it once the installing copy has quit.
            if let eject { ejectDisk(eject, after: ProcessInfo.processInfo.environment[InstallPlace.installedByVariable]) }
        // Installed, but this copy was opened from a temporary place such as a disk image.
        case .elsewhere(let installedAt):
            // Bring the app to the front first.
            bringToFront()
            // An information alert with an option to show the real copy in Finder.
            let alert = NSAlert()
            // Alert title.
            alert.messageText = "MeedyaMuxer was installed, but opened from a temporary place"
            // Explanation text built by InstallPlace.
            alert.informativeText = InstallPlace.elsewhereWords(installedAt: installedAt)
            // First (default) button.
            alert.addButton(withTitle: "OK")
            // Second button: reveal the installed copy.
            alert.addButton(withTitle: "Show in Finder")
            // Second button pressed.
            if alert.runModal() == .alertSecondButtonReturn {
                // Reveal the installed app in Finder.
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: installedAt)])
            }
        }
    }

    /// Input: the mounted volume and the installing copy's process id as text. Side effects: waits up to about 15 seconds for
    /// that process to end, then tries up to four ejects, two seconds apart, and shows an alert if all of them fail.
    /// Eject the disk image once the copy that installed us has gone, checking again that it is what it was.
    private static func ejectDisk(_ volume: URL, after installer: String?) {
        // Run on the main actor; the sleeps below do not block the interface.
        Task { @MainActor in
            // Turn the process id text into a number; nil if the variable was missing or not a number.
            let process = installer.flatMap { pid_t($0) }
            // Wait up to 30 times 0.5 seconds for the installing process to exit.
            for _ in 0..<30 {
                // kill(pid, 0) sends no signal and only tests that the process still exists; leave the loop when it is gone.
                guard let process, kill(process, 0) == 0 else { break }
                // Sleep half a second.
                try? await Task.sleep(nanoseconds: 500_000_000)
            }
            // Up to four attempts to eject.
            for attempt in 0..<4 {
                // Re-check that this is still the disk image the app was started from before ejecting anything.
                guard InstallPlace.ejectCandidate(bundle: Bundle.main.bundleURL,
                                                  // The volume path is passed with a trailing slash to match the form used when it was recorded.
                                                  mountedFrom: volume.path + "/", volumes: URL(fileURLWithPath: "/Volumes"),
                                                  isDiskImage: InstallPlace.isDiskImage) == volume else { return }
                // Eject; try? gives nil if it failed, and success ends the function.
                if (try? NSWorkspace.shared.unmountAndEjectDevice(at: volume)) != nil { return }
                // Wait two seconds between attempts, but not after the last one.
                if attempt < 3 { try? await Task.sleep(nanoseconds: 2_000_000_000) }
            }
            // All attempts failed: make sure the alert is seen, then tell the person.
            bringToFront()
            let alert = NSAlert()
            // Alert title.
            alert.messageText = "The MeedyaMuxer disk could not be ejected"
            // Plain advice.
            alert.informativeText = "You can eject it in the Finder."
            // Show it.
            alert.runModal()
        }
    }

    /// Brings the app to the front. macOS 14 changed the call: `activate()` replaces `activate(ignoringOtherApps:)`.
    static func bringToFront() {
        // Choose the call by macOS version.
        if #available(macOS 14, *) {
            // macOS 14 and later.
            NSApp.activate()
        } else {
            // macOS 13 needs the older form.
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    /// Opens the other copy as a new instance, then quits this one. Inputs: the copy, whether it was moved, and the environment
    /// to hand over (it marks the new copy as just installed). If the new copy cannot open, shows why; a moved app quits
    /// anyway because it can no longer find its own files where it started.
    private static func openAndQuit(_ copy: URL, moved: Bool, environment: [String: String]) {
        // OpenConfiguration says how to launch.
        let configuration = NSWorkspace.OpenConfiguration()
        // Pass the install marker variables to the new copy.
        // The new copy is told which process is quitting, so it does not give way to it (D-325), and this one lets its
        // copy number go first, so the new one is copy 1.
        var environment = environment
        environment[InstallPlace.installedByVariable] = String(getpid())
        configuration.environment = environment
        // The queue is written one last time and then left alone, so this copy can never write over what the new one saves (D-400).
        Workflow.shared.handOverQueue()
        ThisCopy.slots.release()
        // The same app is running (this one), so a new instance is asked for.
        configuration.createsNewApplicationInstance = true
        // Launch the other copy; the completion closure runs on a background queue.
        NSWorkspace.shared.openApplication(at: copy, configuration: configuration) { _, error in
            // Keep the failure text, if any.
            let reason = error?.localizedDescription
            // Go back to the main queue for interface work.
            DispatchQueue.main.async {
                // Tell Swift this is on the main actor, which is already true on the main queue.
                MainActor.assumeIsolated {
                    // This copy quits only once the other one is open.
                    // A nil reason means the open worked, so quit now; otherwise carry on to the message.
                    guard let reason else { NSApp.terminate(nil); return }
                    // This copy stays for now, so it takes its number back and keeps the queue again.
                    ThisCopy.slots.take()
                    Workflow.shared.resumeQueue()
                    // Alert for the failure.
                    let alert = NSAlert()
                    // Title depends on whether the app had been moved.
                    alert.messageText = moved ? "MeedyaMuxer has moved, but could not be opened again" : "The other copy could not be opened"
                    // Where the copy is, what to do, and the system's reason.
                    alert.informativeText = moved
                        ? "It is complete at \(copy.path). This window will quit; open MeedyaMuxer from there in the Finder. (\(reason))"
                        : "Open it in the Finder: \(copy.path). (\(reason))"
                    // Button text depends on whether the app had been moved.
                    alert.addButton(withTitle: moved ? "Quit" : "OK")
                    // Show the alert.
                    alert.runModal()
                    // A moved app can no longer find its own files where it was started from.
                    if moved { NSApp.terminate(nil) }
                }
            }
        // End of the open callback.
        }
    }

    /// Shows an alert and returns the index (0 for the first button) of the button pressed.
    private func ask(_ title: String, _ text: String, _ buttons: [String]) -> Int {
        // Make sure the alert is seen.
        InstallAlerts.bringToFront()
        // Create the alert.
        let alert = NSAlert()
        // Alert title.
        alert.messageText = title
        // Body text.
        alert.informativeText = text
        // Add the buttons in the order given.
        buttons.forEach { alert.addButton(withTitle: $0) }
        // NSAlert numbers buttons from 1000 (first), 1001 (second) and so on; subtracting the first gives 0, 1, 2.
        return alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
    }

    /// The install flow asks this before moving: moving is not allowed while work is open.
    func mayMoveNow() -> Bool { Workflow.shared.installMoveBlocker == nil }

    /// Asks "Install MeedyaMuxer?". Returns whether to install, whether to stop asking, and whether to eject the disk.
    func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool) {
        // Make sure the alert is seen.
        InstallAlerts.bringToFront()
        // Create the alert.
        let alert = NSAlert()
        // Alert title.
        alert.messageText = "Install MeedyaMuxer?"
        // Body text, naming the new place.
        alert.informativeText = "MeedyaMuxer can install itself into the MeedyaSuite folder in Applications, where MeedyaDL "
            + "and the other MeedyaSuite apps go, and open from there.\n\nNew place: \(target.path)"
        // Install is the first (default) button.
        alert.addButton(withTitle: "Install")
        // Not Now is bound to the Escape key ("\u{1b}").
        alert.addButton(withTitle: "Not Now").keyEquivalent = "\u{1b}"
        // Check box for the disk eject; only shown when a disk is being used.
        let ejecting = NSButton(checkboxWithTitle: "Eject the MeedyaMuxer disk afterwards", target: nil, action: nil)
        // Only when there is a disk to eject.
        if eject != nil {
            // Ticked by default.
            ejecting.state = .on
            // Size the check box to its title.
            ejecting.sizeToFit()
            // Place it under the message.
            alert.accessoryView = ejecting
        }
        // Show the "Don't ask again" box only when the caller allows it.
        alert.showsSuppressionButton = mayStopAsking
        // Its label.
        alert.suppressionButton?.title = "Don't ask again"
        // Show the alert; true when the first button was pressed.
        let install = alert.runModal() == .alertFirstButtonReturn
        // Return the three answers; each tick box counts only if it was offered.
        return (install, mayStopAsking && alert.suppressionButton?.state == .on, eject != nil && ejecting.state == .on)
    }

    /// Asks "Keep MeedyaMuxer with your other apps?". Returns whether to move and whether to stop asking.
    func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool) {
        // Make sure the alert is seen.
        InstallAlerts.bringToFront()
        // Create the alert.
        let alert = NSAlert()
        // Alert title.
        alert.messageText = "Keep MeedyaMuxer with your other MeedyaSuite apps?"
        // Body text, naming the new place.
        alert.informativeText = "MeedyaMuxer can move itself into the MeedyaSuite folder in Applications, where MeedyaDL and the "
            + "other MeedyaSuite apps go. It works the same either way.\n\nNew place: \(target.path)"
        // Move is the first (default) button.
        alert.addButton(withTitle: "Move")
        // Keep Here is bound to Escape.
        alert.addButton(withTitle: "Keep Here").keyEquivalent = "\u{1b}"
        // Show the "Don't ask again" box only when allowed.
        alert.showsSuppressionButton = mayStopAsking
        // Its label.
        alert.suppressionButton?.title = "Don't ask again"
        // Show the alert; true when Move was pressed.
        let move = alert.runModal() == .alertFirstButtonReturn
        // Return both answers.
        return (move, mayStopAsking && alert.suppressionButton?.state == .on)
    }

    /// An older or same-version copy is already in the MeedyaSuite folder: replace it, open it, or cancel.
    func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice {
        // Index of the pressed button.
        let answer = ask("A copy is already in the MeedyaSuite folder",
                         "A copy of MeedyaMuxer \(there.versionWords) is already in the MeedyaSuite folder. This copy is "
                         + "\(running.versionWords). If you replace it, the copy there goes to the Trash.",
                         ["Replace the Older Copy", "Open That Copy", "Cancel"])
        // Map the index to the choice enum.
        return answer == 0 ? .replace : (answer == 1 ? .open : .cancel)
    }

    /// A newer copy is already in the MeedyaSuite folder and is left alone. Returns true to open it.
    func newerCopyThere(_ there: InstallCopy) -> Bool {
        // Ask; the result is true when the first button (open it) was pressed.
        ask("A newer copy is already in the MeedyaSuite folder",
            "MeedyaMuxer \(there.versionWords) is already there, and is left as it is. This copy is left where it is too.",
            ["Open the Newer Copy", "Cancel"]) == 0
    }

    /// Another copy under an earlier name is in Applications. Returns true to move it to the Trash.
    func trashOtherCopy(_ copy: InstallCopy) -> Bool {
        // Ask; the result is true when the second button (Move to Trash) was pressed.
        ask("Another copy, \"\(copy.name)\", is also in Applications",
            "It is MeedyaMuxer \(copy.versionWords), possibly under an earlier name. Move it to the Trash? You can put it "
            + "back from there.", ["Keep It", "Move to Trash"]) == 1
    }

    /// Shows an install problem. A permission problem also offers to show the folder in Finder.
    func report(_ problem: InstallProblem, bundle: URL) {
        // Not allowed to write into Applications.
        if problem == .noPermission {
            // The second button means Show in Finder.
            if ask("MeedyaMuxer was not moved", problem.message, ["OK", "Show in Finder"]) == 1 {
                // The MeedyaSuite folder inside Applications.
                let suite = InstallPlace.folder(in: InstallPlace.applications)
                // Select that folder, or Applications itself if the folder does not exist yet.
                let place = FileManager.default.fileExists(atPath: suite.path) ? suite : InstallPlace.applications
                // Reveal the app and the folder together.
                NSWorkspace.shared.activateFileViewerSelecting([bundle, place])
            }
            // Done with this problem.
            return
        }
        // Every other problem is an OK-only message; `_ =` discards the unused button index.
        _ = ask("MeedyaMuxer", problem.message, ["OK"])
    }

    /// The older copy could not be trashed: tells the person where it is and offers to reveal it.
    func reportOldCopyLeft(at url: URL) {
        // Show the alert; the second button reveals the copy in Finder.
        if ask("The older copy was not put in the Trash",
               "MeedyaMuxer was installed. The copy it replaced could not be put in the Trash and is still at \(url.path), in a "
               + "temporary folder of macOS; drag it to the Trash in the Finder.", ["OK", "Show in Finder"]) == 1 {
            // Reveal the leftover copy.
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }
}

/// Handles app termination while work is running.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    /// This is where launch-time work is started: the install offer, the leftovers scan, the power-off watch and automation.
    /// Offer, once the app is up and before anything is added, to move into the MeedyaSuite folder in Applications
    /// (D-140). It is only offered when the app was opened from directly inside Applications.
    /// The work is deferred to the next main-queue turn so the first window is already up, and the closure is marked as
    /// running on the main actor (true on the main queue). The first call offers to install or move the app.
    func applicationDidFinishLaunching(_ notification: Notification) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                if ThisCopy.steppingAside { return ThisCopy.handOver() }
                if ThisCopy.seesToInstall { InstallAlerts.atLaunch() }
                // Bring back the waiting queue of last time, waiting and never started (D-315).
                // End any Live Activity a crashed earlier run left on screen (D-440).
                LiveActivityBridge.shared.endLeftovers()
                Workflow.shared.restoreSavedQueue()
                // Look for temporary files an earlier run may have left behind.
                // Another copy's running job owns files that would look left over (D-326).
                if !ThisCopy.otherOpen { Workflow.shared.findLeftovers() }
                // Start listening for a shutdown or logout.
                Workflow.shared.watchForPowerOff()
                // Start the folder watcher that feeds the queue.
                AutomationModel.shared.start()
            }
        }
    }

    /// Before any window opens: with the setting off, a launch that finds another copy open gives way to it (D-325).
    func applicationWillFinishLaunching(_ notification: Notification) {
        let allowed = UserDefaults.standard.bool(forKey: InstanceSlots.settingKey)
        ThisCopy.steppingAside = InstanceSlots.stepsAside(allowed: allowed, number: ThisCopy.number,
                                                          earlierOpen: !ThisCopy.slots.earlier().isEmpty,
                                                          olderOpen: !ThisCopy.olderCopies.isEmpty)
        // No Dock icon and no windows while it hands over.
        if ThisCopy.steppingAside {
            NSApplication.shared.setActivationPolicy(.prohibited)
            return
        }
        ThisCopy.exportEnvironment()
        ChapterPictureFolder.otherCopyOpen = { MainActor.assumeIsolated { ThisCopy.otherOpen } }
    }

    /// Receive files from Open With and the Dock icon.
    func application(_ application: NSApplication, open urls: [URL]) {
        if ThisCopy.steppingAside { ThisCopy.handedFiles += urls; return }
        // Hand the opened files to the workflow, which adds them to the list.
        Workflow.shared.openFiles(urls)
    }

    /// Leave no preview tool running behind the app.
    func applicationWillTerminate(_ notification: Notification) {
        // A launch that gave way started nothing.
        if ThisCopy.steppingAside { return }
        // The waiting queue is written once more, so nothing added a moment ago is lost (D-315).
        Workflow.shared.saveQueueNow()
        // End the Live Activity so nothing stays in the menu bar after quitting (D-440).
        LiveActivityBridge.shared.endAllNow()
        // Release any "keep awake" holds taken during a job.
        AwakeKeeper.shared.releaseAll()
        // Stop listening for shutdown.
        Workflow.shared.stopWatchingPowerOff()
        // Stop the folder watcher.
        AutomationModel.shared.stop()
        // Stop any background checks for Auro-3D tracks.
        Workflow.shared.stopAuroChecks()
        // Quit the helper group (the helper processes shared by the MeedyaSuite apps).
        HelperGroup.quit()
    }

    /// Quit decision. Returns terminateCancel to stay, terminateLater when a stop is running and the app will quit itself
    /// afterwards, or terminateNow. Order: chapter-editor save in progress, unsaved chapter edits, a job to stop, a workflow
    /// that cannot be stopped.
    /// Ask before quitting with a worker operation still running.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // What the chapter editor is doing right now.
        let chapters = ChapterEditorModel.unsavedWork
        // Becomes true once the person chose to quit despite a save in progress; that skips the unsaved-changes question.
        var quitAnyway = false
        // A save is in progress.
        if let what = chapters.saving {
            // Alert.
            let alert = NSAlert()
            // Title says what the editor is doing.
            alert.messageText = "The chapter editor is still \(what)"
            // Body: explains that the file is never left half-written, because the swap step is allowed to finish.
            alert.informativeText = "Wait for it to finish, or choose Quit Anyway. Quit Anyway asks the helper to stop and waits a few "
                + "seconds for it. The file is never left half-written: the new chapters are made in a separate copy, and the "
                + "last step that swaps the copy in is allowed to finish, so the file ends up either exactly as it was or fully saved. "
                + "Chapter changes that are not saved yet are lost."
            // First button keeps waiting.
            alert.addButton(withTitle: "Keep Waiting")
            // Quit Anyway is shown as destructive.
            alert.addButton(withTitle: "Quit Anyway").hasDestructiveAction = true
            // Anything but Quit Anyway cancels the quit.
            guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
            // Remember that the person accepted.
            quitAnyway = true
        }
        // Unsaved chapter edits that are not already being saved.
        if chapters.dirty && !quitAnyway {
            // Alert.
            let alert = NSAlert()
            // Title.
            alert.messageText = "Quit with unsaved chapter changes?"
            // Body.
            alert.informativeText = "The chapter editor has changes that are not saved. They are lost if you quit now."
            // First button keeps editing.
            alert.addButton(withTitle: "Keep Editing")
            // Quit Without Saving is destructive.
            alert.addButton(withTitle: "Quit Without Saving").hasDestructiveAction = true
            // Anything but Quit Without Saving cancels.
            if alert.runModal() != .alertSecondButtonReturn { return .terminateCancel }
        }
        // Waiting jobs are saved and come back next time, still waiting (D-315, D-387): asked first, but never holding up a shut down.
        // When a job is also running, its own question below says it too.
        let waiting = Workflow.shared.pendingJobs.count
        // Not asked when the queue was just handed to a copy opening in place of this one: that copy has the jobs (D-400).
        if waiting > 0 && !Workflow.shared.running && !Workflow.shared.powerOffRequested && !Workflow.shared.queueHandedOver {
            let alert = NSAlert()
            alert.messageText = "Quit with jobs waiting?"
            alert.informativeText = QueueJobRules.waitingWords(waiting, kept: Workflow.shared.queueIsKept) + " Your files are not changed."
            alert.addButton(withTitle: "Stay")
            alert.addButton(withTitle: "Quit")
            guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
        }
        // The Mac is shutting down: quit without a question.
        if Workflow.shared.canStop && Workflow.shared.powerOffRequested {
            // are removed, and the app quits, without a question that would hold the shutdown up.
            // The Mac is being shut down, restarted or logged out of: the job is stopped as Stop does, its working files
            // are removed, and the app quits, without a question that would hold the shutdown up.
            // Stop any size or duration measuring.
            Workflow.shared.stopMeasuring()
            // Stop chapter helper processes.
            ChapterEditorModel.stopWorkers()
            // Stop the job, clean up, then quit; terminateLater tells macOS to wait for that.
            Workflow.shared.stopThenQuit()
            // Delay the quit until the stop finishes.
            return .terminateLater
        }
        // A job is running and the person is quitting.
        if Workflow.shared.canStop {
            // Also what a logout asks: the job can be stopped cleanly, as Stop does, and then the app quits.
            // Alert.
            let alert = NSAlert()
            // Title.
            alert.messageText = "A job is still running"
            // Body: says what Stop and Quit does.
            alert.informativeText = "Stop and Quit ends it as Stop does: the unfinished output and its working files are "
                + "removed and your files are not changed. Keep Running leaves it and does not quit."
                + (waiting > 0 && !Workflow.shared.queueHandedOver ? " " + QueueJobRules.waitingWords(waiting, kept: Workflow.shared.queueIsKept) : "")
            // Safe default button.
            alert.addButton(withTitle: "Keep Running")
            // Second button stops and quits.
            alert.addButton(withTitle: "Stop and Quit")
            // Anything but Stop and Quit cancels the quit.
            guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
            // Stop measuring.
            Workflow.shared.stopMeasuring()
            // Stop chapter helpers.
            ChapterEditorModel.stopWorkers()
            // Stop the job and then quit.
            Workflow.shared.stopThenQuit()
            // Wait for the stop to finish before quitting.
            return .terminateLater
        }
        // Not running: the person may quit at once.
        guard Workflow.shared.running else {
            // Stop measuring.
            Workflow.shared.stopMeasuring()
            // Stop chapter helpers (trailing note below explains why).
            ChapterEditorModel.stopWorkers()   // a read still running, or a save the person chose to quit on
            // Quit now.
            return .terminateNow
        }
        // A workflow is open that cannot be stopped (a prompt, for example): refuse to quit and say why.
        let alert = NSAlert()
        // Title.
        alert.messageText = "A workflow is still open"
        // Body.
        alert.informativeText = "Wait for it to finish, press Stop for a remux or join, or cancel its current prompt before quitting."
        // Show the alert.
        alert.runModal()
        // Stay open.
        return .terminateCancel
    }
}

/// Used by the metadata editor sheet: edits are kept here until saved so cancelling leaves the original untouched.
/// Properties: `editing` is on while the editor is active; `fields` holds edited descriptive fields, `tracks` edited
/// track names and `trackProperties` other per-track changes (keyed by track id), and `selectedTrack` the track shown.
/// Keeps uncommitted descriptive and track changes independent of the original snapshot.
private final class MetadataDraft: ObservableObject {
    // True while the editor is active.
    @Published var editing = false
    // Edited descriptive fields.
    @Published var fields: [String: String] = [:]
    // Edited track names, keyed by track id.
    @Published var tracks: [String: String] = [:]
    // Other per-track changes, keyed by track id then property name.
    @Published var trackProperties: [String: [String: String]] = [:]
    // Edited MeedyaMeta fields by field id, and edited sound marks by track id (D-317).
    @Published var custom: [String: String] = [:]
    @Published var marks: [String: String] = [:]
    // Track shown in the editor; "file" means the file-level fields.
    @Published var selectedTrack: String? = "file"

    /// Discards every edit and leaves edit mode; the selected track is kept.
    /// Return to the original document without changing the selected track.
    func resetEdits() {
        // Clear the field edits.
        fields = [:]
        // Clear the track-name edits.
        tracks = [:]
        // Clear the per-track property edits.
        trackProperties = [:]
        custom = [:]
        marks = [:]
        // Leave edit mode.
        editing = false
    }

    /// True when anything has been changed, so the save button can be enabled.
    var hasEdits: Bool {
        !fields.isEmpty || !tracks.isEmpty || !trackProperties.isEmpty || !custom.isEmpty || !marks.isEmpty
    }
}

/// Holds the choices of the language picker: code is the language tag (for example "fr-CA"), name the localised label.
/// Pairs a language tag with a localized label for the searchable picker.
private struct TrackLanguage: Identifiable {
    // Identifiable needs an id; the tag is unique.
    var id: String { code }
    // Language tag.
    let code: String
    // Display name.
    let name: String

    /// Built once, the first time it is used. Output: every ISO language plus bundled regional variants, without "und",
    /// sorted by localised name (shorter tags first for equal names) so the picker is easy to search.
    /// Combines system language names and bundled regional variants for display and search.
    static let choices: [TrackLanguage] = {
        // Start from the system's list of ISO language codes.
        var codes = Set(Locale.LanguageCode.isoLanguageCodes.map(\.identifier))
        // Add regional variants from the bundled language-names.txt, if it can be read.
        if let resource = Bundle.main.url(forResource: "language-names", withExtension: "txt"),
           let names = try? String(contentsOf: resource, encoding: .utf8) {
            // Ignore comment lines (those starting with #).
            for line in names.split(whereSeparator: \.isNewline) where !line.hasPrefix("#") {
                // A line looks like "code1,code2=Name"; take the part before "=" and split it into codes.
                let aliases = line.prefix(while: { $0 != "=" }).split(separator: ",")
                // Each alias is a separate code.
                for alias in aliases {
                    // Trim stray spaces.
                    let code = alias.trimmingCharacters(in: .whitespaces)
                    // Keep only regional forms such as "pt-BR", which contain a hyphen...
                    if code.contains("-"),
                       // ...and match language-subtag-extra-subtags (lowercase letters and digits), so odd entries are ignored.
                       code.range(of: #"^[a-z]{2,3}(?:-[a-z0-9]{1,8})+$"#, options: .regularExpression) != nil {
                        // Add the code (a Set ignores duplicates).
                        codes.insert(code)
                    }
                }
            }
        }
        // "und" (undetermined) is not a real choice in the picker.
        codes.remove("und")
        // Turn each code into a TrackLanguage and drop codes the system cannot name (the name would equal the code).
        return codes.compactMap { code -> TrackLanguage? in
            // Localised name.
            let name = displayName(for: code)
            // Skip unnamed codes.
            return name == code ? nil : TrackLanguage(code: code, name: name)
        }
        // Sort by name using the system's natural order.
        .sorted {
            // Compare names the way a person reads them (case and accent aware).
            let order = $0.name.localizedStandardCompare($1.name)
            // For equal names, order by tag length and then tag so the result is stable.
            return order == .orderedSame ? ($0.code.count, $0.code) < ($1.code.count, $1.code) : order == .orderedAscending
        }
    }()

    /// Input: a tag such as "fr", "pt-BR" or a custom tag. Output: the localised name, or the tag itself when the system
    /// does not know it, so custom tags are kept rather than lost. Empty or "und" gives "Undetermined".
    /// Look up a localized language or region name while preserving unknown custom tags.
    static func displayName(for code: String) -> String {
        // Undetermined or empty.
        if code == "und" || code.isEmpty { return "Undetermined" }
        // The user's language settings decide the display language.
        let locale = Locale.current
        // A regional tag: the system wants an underscore ("pt_BR") instead of a hyphen.
        if code.contains("-") {
            // Fall back to the tag if the system has no name.
            return locale.localizedString(forIdentifier: code.replacingOccurrences(of: "-", with: "_")) ?? code
        }
        // A plain language code; fall back to the tag when unknown.
        return locale.localizedString(forLanguageCode: code) ?? code
    }
}

/// This is the Language row of the track editor. It wraps LanguageTagField so the metadata editor and the chapter editor
/// show the same control and apply the same tag rules; the field's value is a BCP 47 style tag (for example "en" or "pt-BR").
/// The track's language: the shared picker (language, script and region, checked by the worker against the IANA
/// registry), the same one the chapter editor uses (D-123).
private struct TrackLanguagePicker: View {
    // Two-way link to the language tag held by the editor's draft; typing here changes the draft directly.
    @Binding var selection: String

    // The row: a label on the left and the shared tag field on the right.
    var body: some View {
        // LabeledContent lays out a label beside its content and takes part in the MetadataFieldLayout style.
        LabeledContent("Language") {
            // Pass the binding through so the field edits the same string.
            LanguageTagField(language: $selection)
        }
    }
}

/// This LabeledContentStyle controls how every row of the metadata editor is laid out, so all labels line up in one
/// column and the values (text fields, pickers) can stretch to the available width.
/// Keeps metadata labels aligned while allowing values and controls to expand.
private struct MetadataFieldLayout: LabeledContentStyle {
    /// Input: the row's label and content views. Output: a top-aligned HStack with a fixed-width label column.
    /// Give the label its own wrapping column and the value the remaining width.
    func makeBody(configuration: Configuration) -> some View {
        // Top alignment keeps the label level with the first line of a multi-line value; 12 points between the columns.
        HStack(alignment: .top, spacing: 12) {
            // The label view supplied by LabeledContent.
            configuration.label
                // Secondary colour so labels read as captions beside the values.
                .foregroundStyle(.secondary)
                // Let a long label wrap onto more lines instead of being cut off (vertical true), but not widen.
                .fixedSize(horizontal: false, vertical: true)
                // Fixed 132-point column so every label starts and ends in the same place.
                .frame(width: 132, alignment: .leading)
            // The value or control view.
            configuration.content
                // Take all the remaining width and start at the leading edge.
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// This is the sheet that shows a file's metadata (title, plot, genres and so on) and its tracks, and in edit mode lets the
/// person change them. Inputs: the workflow (for running state and actions), the read-only snapshot `document` from the
/// worker, and the draft that holds the unsaved edits. Nothing is written until Save or Export is pressed.
/// Presents the file snapshot and track settings without changing playback-critical fields.
private struct MetadataEditor: View {
    // Observed so the sheet redraws when the running flag, status text or log change.
    @ObservedObject var workflow: Workflow
    // The snapshot read from the file; never modified here, edits live in the draft.
    let document: MetadataDocument
    // Observed so edits made by controls redraw the views that show them.
    @ObservedObject var draft: MetadataDraft

    /// Makes a Binding for one field. Reading gives the edited value if there is one, otherwise the original. Writing stores
    /// the value, or removes the entry when it equals the original, so "changed back" counts as no change.
    /// Inputs: the key, the original text, and the dictionary of changes to use.
    /// Get: the changed value, or the original when there is no change.
    /// Bind displayed values to the draft and drop entries that are restored to their original value.
    private func value(_ key: String, _ original: String, _ changes: Binding<[String: String]>) -> Binding<String> {
        // Set: store only real differences (nil removes the key from the dictionary).
        Binding(get: { changes.wrappedValue[key] ?? original }, set: { value in
            changes.wrappedValue[key] = value == original ? nil : value
        })
    }

    /// Gives the current text of one property of one track: the draft's edit if there is one, otherwise the value in the snapshot.
    /// Used to read values; the Binding overload below is used to write them.
    /// Resolve or update a track property against the read-only snapshot and current draft.
    private func trackValue(_ track: MetadataDocument.Track, _ key: String) -> String {
        // Draft first, then the snapshot's option with the same id, then an empty string.
        draft.trackProperties[track.id]?[key] ?? track.options.first { $0.id == key }?.value ?? ""
    }

    /// Gives a Binding for one track property (for example language, default flag, fallback) so controls can edit it. Writing
    /// the original value removes the edit, and an empty set of edits for a track removes that track's entry altogether.
    /// Resolve or update a track property against the read-only snapshot and current draft.
    private func trackValue(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption) -> Binding<String> {
        // Get: use the value function above.
        Binding(get: { trackValue(track, option.id) }, set: { value in
            // Set: copy this track's current changes (or start empty).
            var changes = draft.trackProperties[track.id] ?? [:]
            // Store only differences from the original.
            changes[option.id] = value == option.value ? nil : value
            // Remove the track's entry when it has no changes left, so hasEdits becomes false.
            draft.trackProperties[track.id] = changes.isEmpty ? nil : changes
        })
    }

    /// Suggests a language for a video track with none: the language of the original-language audio tracks, but only if they
    /// all agree. Output: a lower-case tag, or nil when there are none, they differ, or the tag means "unknown" (und, mul, zxx, mis).
    /// Suggests a language only when every original audio track agrees on one known tag.
    private var originalAudioLanguage: String? {
        // Audio tracks marked "original" (the track's original-language flag is "1"), including any edits in the draft.
        let languages = document.tracks.filter {
            $0.mediaKind == "audio" && trackValue($0, "original") == "1"
        // Their language tags, trimmed and lower-cased so "EN " and "en" match.
        }.map { trackValue($0, "language").trimmingCharacters(in: .whitespaces).lowercased() }
        // A Set drops duplicates; one member means all agree.
        let known = Set(languages)
        // Exactly one distinct language is required.
        guard known.count == 1, let language = known.first,
              // Reject the codes that say "no language": und (undetermined), mul (multiple), zxx (no linguistic content), mis (uncoded).
              !["", "und", "mul", "zxx", "mis"].contains(language.split(separator: "-").first.map(String.init) ?? "") else {
            // Nothing useful to suggest.
            return nil
        }
        // All originals agree on a real language.
        return language
    }

    /// The text shown for a track in lists and menus: its description, plus the title when it has one. The title can be an
    /// unsaved edit, so the draft is checked first.
    /// Identify a track by its numbered description and current display title.
    private func trackLabel(_ track: MetadataDocument.Track) -> String {
        // Edited title first, otherwise the title read from the file.
        let title = draft.tracks[track.id] ?? track.title
        // An em dash joins the description and the title; a track with no title shows only the description.
        return title.isEmpty ? track.label : "\(track.label) — \(title)"
    }

    /// The tracks a fallback or subtitle-reference menu may offer. For "fallback" (another encoding of the same audio mix) only
    /// audio tracks with a different codec qualify; otherwise subtitle tracks are offered. The currently chosen track always stays in the
    /// list so it is not lost from the menu.
    /// Limit fallback and subtitle choices to other compatible visible tracks.
    private func referenceOptions(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption)
    -> [MetadataDocument.Track] {
        // "fallback" points at audio; any other reference points at a subtitle track.
        let kind = option.id == "fallback" ? "audio" : "subtitle"
        // Keep tracks that are not this track itself, can be edited, and are of the right kind.
        return document.tracks.filter {
            $0.id != track.id && $0.editable && $0.mediaKind == kind &&
            // For audio, allow only a different codec (a fallback in the same codec adds nothing), or the track already chosen.
            (kind != "audio" || $0.codec != track.codec || $0.id == trackValue(track, option.id))
        }
    }

    /// Draws the control for one editable track property. Editing mode: a toggle for flags, a picker for references, the shared
    /// language field for language, and a text field for anything else. Read-only mode: plain text. `kind` strings come from the worker.
    /// ViewBuilder lets the if/else and switch below return different views.
    /// Render the appropriate control for each permitted native track property.
    @ViewBuilder
    private func trackField(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption) -> some View {
        // The Binding for this property.
        let setting = trackValue(track, option)
        // Editing mode.
        if draft.editing {
            // The worker says what kind of value this is.
            switch option.kind {
            // A yes/no flag.
            case "flag":
                // Toggle backed by "1" or "0" text, the form in which the worker stores flags.
                Toggle(option.label, isOn: Binding(get: { setting.wrappedValue == "1" },
                                                    // Writing converts true/false back to "1"/"0".
                                                    set: { setting.wrappedValue = $0 ? "1" : "0" }))
            // A choice of another track (fallback audio, or the subtitle associated with an audio track).
            case "reference":
                // Label on the left, picker on the right.
                LabeledContent(option.label) {
                    // The picker's selection is the id of the chosen track.
                    Picker(option.label, selection: setting) {
                        // "None" is the empty id.
                        Text("None").tag("")
                        // One entry per allowed track, showing its label and tagged with its id.
                        ForEach(referenceOptions(track, option)) { other in Text(trackLabel(other)).tag(other.id) }
                    }
                    // The label is shown by LabeledContent, so hide the picker's own.
                    .labelsHidden()
                    // Let the picker use the full width.
                    .frame(maxWidth: .infinity)
                }
                // Tooltip text depends on which reference this is.
                .help(option.id == "fallback" ? "Choose another encoding of the same audio mix." :
                    "Choose the subtitle track associated with this audio.")
            // Text properties named "language" get the shared language field instead of a plain text box.
            case "text" where option.id == "language":
                // The shared picker edits the same binding.
                TrackLanguagePicker(selection: setting)
                // A video track with no language can take the language of the original audio.
                if track.mediaKind == "video",
                   // Only when it is empty or "und", and the suggestion exists.
                   ["", "und"].contains(setting.wrappedValue.lowercased()), let language = originalAudioLanguage {
                    // One click fills in the suggestion.
                    Button("Use Original Audio Language (\(language))") { setting.wrappedValue = language }
                }
            // Any other text property: a labelled text field.
            default:
                // Label on the left, field on the right.
                LabeledContent(option.label) {
                    // The "track_source" property gets a hint of what to type.
                    TextField(option.label, text: setting,
                              prompt: option.id == "track_source" ? Text("e.g. Blu-ray, a service or a release") : nil)
                        // Hide the field's own label; LabeledContent shows it.
                        .labelsHidden()
                }
                // For track_source, explain that MP4 and MOV cannot hold this note (MKV can); other fields have no tooltip.
                .help(option.id == "track_source" ? "Where this track came from, for example the release or the service. "
                    + "Saved as a track note in MKV; MP4 and MOV cannot hold it." : "")
            }
        } else {
            // Read-only mode: show the current value as text.
            let value = setting.wrappedValue
            // Same label column as in edit mode so the layout does not jump.
            LabeledContent(option.label) {
                // Show according to the kind of value.
                switch option.kind {
                case "flag":
                    // Flags read "Yes" or "No".
                    Text(value == "1" ? "Yes" : "No")
                case "reference":
                    // A reference shows the label of the track it points to, or "None".
                    Text(document.tracks.first { $0.id == value }.map(trackLabel) ?? "None")
                case "text" where option.id == "language":
                    // Language shows the readable name and the tag, for example "French (fr)".
                    Text("\(TrackLanguage.displayName(for: value)) (\(value))")
                default:
                    // Anything else shows the text, or an em dash when empty.
                    Text(value.isEmpty ? "—" : value)
                }
            }
        }
    }

    /// The "Made for headphones / fold-down" picker of one audio track (D-317, D-318). Changing it also changes the track
    /// name in the draft (a word is added or taken away), so what is seen is what is saved.
    @ViewBuilder
    private func markField(_ track: MetadataDocument.Track, _ mark: MetadataDocument.Mark) -> some View {
        let current = draft.marks[track.id] ?? mark.value
        LabeledContent("Made for headphones / fold-down") {
            VStack(alignment: .leading, spacing: 2) {
                if draft.editing && mark.editable {
                    Picker("Made for headphones / fold-down", selection: Binding(get: { current }, set: { new in
                        let title = MetadataMarks.title(draft.tracks[track.id] ?? track.title, original: track.title,
                                                        originalMark: mark.value, from: current, to: new)
                        draft.tracks[track.id] = title == track.title ? nil : title
                        draft.marks[track.id] = new == mark.value ? nil : new
                    })) {
                        ForEach(mark.choices) { choice in Text(choice.label).tag(choice.id) }
                    }
                    .labelsHidden()
                    .frame(maxWidth: .infinity)
                } else {
                    Text(mark.choices.first { $0.id == current }?.label ?? current)
                }
                if current != mark.value {
                    Text("Marked by you.").font(.caption).foregroundStyle(.secondary)
                } else if current != "none" {
                    Text("From the file.").font(.caption).foregroundStyle(.secondary)
                }
                if !mark.note.isEmpty {
                    Text(mark.note).font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    /// One MeedyaMeta custom field (D-317): the control its kind asks for while editing, plain text otherwise.
    @ViewBuilder
    private func customRow(_ field: MetadataDocument.CustomField) -> some View {
        let text = value(field.id, field.value, $draft.custom)
        let choices = field.choices ?? []
        LabeledContent(field.label) {
            VStack(alignment: .leading, spacing: 2) {
                if draft.editing && field.editable {
                    switch field.kind {
                    case "flag", "choice":
                        Picker(field.label, selection: text) {
                            ForEach(choices) { choice in Text(choice.label).tag(choice.id) }
                        }
                        .labelsHidden()
                        .frame(maxWidth: .infinity)
                    case "multi":
                        ForEach(choices) { choice in
                            Toggle(choice.label, isOn: Binding(
                                get: { MetadataMarks.parts(text.wrappedValue).contains(choice.id) },
                                set: { on in
                                    let changed = MetadataMarks.toggled(text.wrappedValue, choice.id, on: on,
                                                                        order: choices.map(\.id))
                                    // The same ticks as the file's are no change, however the file spells them.
                                    text.wrappedValue = Set(MetadataMarks.parts(changed))
                                        == Set(MetadataMarks.parts(field.value)) ? field.value : changed
                                }))
                        }
                    case "choiceText":
                        HStack {
                            TextField(field.label, text: text).labelsHidden()
                            Menu("Suggestions") {
                                ForEach(choices) { choice in Button(choice.label) { text.wrappedValue = choice.id } }
                            }
                            .fixedSize()
                        }
                    case "longtext":
                        TextEditor(text: text).frame(minHeight: 48).accessibilityLabel(field.label)
                    case "language":
                        LanguageTagField(language: text)
                    default:
                        TextField(field.label, text: text,
                                  prompt: field.kind == "time" ? Text("0:00:00.000") : nil).labelsHidden()
                    }
                } else {
                    let shown = field.choices?.first { $0.id == field.value }?.label ?? field.value
                    Text(shown.isEmpty ? "—" : shown)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
                if !field.note.isEmpty {
                    Text(field.note).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .help(field.help)
    }

    /// The sheet body: wraps the content in a scroll view that only scrolls when the window is shorter than 460 points.
    var body: some View {
        // ScrollsWhenCramped is this app's own wrapper that scrolls only when needed.
        ScrollsWhenCramped(minimumHeight: 460) { content }
    }

    /// Left: a list holding "File Metadata" and every track. Right: the fields of whatever is selected. Below: hints, progress,
    /// the Run Log after a failure, and the action buttons (which change between viewing and editing).
    private var content: some View {
        // Everything stacked from the top with 12 points between parts.
        VStack(alignment: .leading, spacing: 12) {
            // File name as the heading, or "Metadata" before a file is chosen.
            Text(workflow.metadataSource?.lastPathComponent ?? "Metadata")
                .font(.headline)
                // Allow the file name to be selected and copied.
                .textSelection(.enabled)
            // A split view with a draggable divider: track list on the left, details on the right.
            HSplitView {
                // The selection is stored in the draft, so it survives redraws.
                List(selection: $draft.selectedTrack) {
                    // First row is the file-level metadata; the tag "file" matches the draft's default selection.
                    Label("File Metadata", systemImage: "tag").tag("file")
                    // A section with the track count in its heading.
                    Section("Tracks (\(document.tracks.count))") {
                        // One row per track in the snapshot.
                        ForEach(document.tracks) { track in
                            VStack(alignment: .leading, spacing: 2) {
                                // Description of the track in small type.
                                Text(track.label).font(.caption)
                                // Show the edited title when there is one.
                                let title = draft.tracks[track.id] ?? track.title
                                // Only show a title line when there is something to show.
                                if !title.isEmpty { Text(title).lineLimit(2) }
                            }
                            // The track id links this row to the list selection.
                            .tag(track.id)
                            // VoiceOver reads the row's two lines as one item.
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                // Narrow list that can be resized.
                .frame(minWidth: 175, idealWidth: 235)
                // The details side scrolls when it is taller than the sheet.
                ScrollView {
                    // Vertical stack of the selected item's controls.
                    VStack(alignment: .leading, spacing: 12) {
                        // A track is selected: find it in the snapshot.
                        if let track = document.tracks.first(where: { $0.id == draft.selectedTrack }) {
                            // Track name as the heading.
                            Text(track.label).font(.headline)
                            // Track title row.
                            LabeledContent("Track title") {
                                // Editable only when in edit mode and the track allows it.
                                if draft.editing && track.editable {
                                    // The Binding comes from value(), so reverting to the original removes the edit.
                                    TextField("Track title", text: value(track.id, track.title, $draft.tracks))
                                        // Hide the field's own label.
                                        .labelsHidden()
                                } else {
                                    // Read-only title; an em dash stands for none.
                                    Text(track.title.isEmpty ? "—" : track.title).textSelection(.enabled)
                                }
                            }
                            // Explain why nothing can be changed.
                            if !track.editable {
                                // Secondary colour so it reads as a note.
                                Text("This track is read-only.").foregroundStyle(.secondary)
                            }
                            // One control per property this track allows to be edited.
                            ForEach(track.options) { trackField(track, $0) }
                            if let mark = track.mark { markField(track, mark) }
                        // No track selected: show the file-level fields.
                        } else {
                            // Heading is Episode or Movie, depending on what the lookup found.
                            Text(document.kind == "episode" ? "Episode" : "Movie").font(.headline)
                            // One row per descriptive field (title, plot, genres and so on).
                            ForEach(document.fields) { field in
                                // Label on the left, control on the right.
                                LabeledContent(field.label) {
                                    // Editing mode.
                                    if draft.editing {
                                        // Binding to this field's edit.
                                        let text = value(field.id, field.value, $draft.fields)
                                        // A field with a fixed list of choices (for example a rating) uses a picker.
                                        if let choices = field.choices {
                                            // Selection is the chosen id.
                                            Picker(field.label, selection: text) {
                                                // One entry per choice.
                                                ForEach(choices) { choice in Text(choice.label).tag(choice.id) }
                                            }
                                            // The row label is shown by LabeledContent.
                                            .labelsHidden()
                                            // Fill the width.
                                            .frame(maxWidth: .infinity)
                                        // Long text fields use a multi-line editor.
                                        } else if field.multiline {
                                            // A TextEditor is SwiftUI's multi-line text box.
                                            TextEditor(text: text)
                                                // The plot is taller than other long fields.
                                                .frame(minHeight: field.id == "plot" ? 82 : 48)
                                                // Give VoiceOver the field name, which a TextEditor does not have.
                                                .accessibilityLabel(field.label)
                                        // A one-line field.
                                        } else {
                                            // Single-line text box without its own label.
                                            TextField(field.label, text: text).labelsHidden()
                                        }
                                    // Read-only mode.
                                    } else {
                                        // Show the label of the chosen choice if the field has choices, otherwise the stored value.
                                        let text = field.choices?.first { $0.id == field.value }?.label ?? field.value
                                        // An em dash stands for an empty value.
                                        Text(text.isEmpty ? "—" : text)
                                            // Let long values wrap onto more lines.
                                            .fixedSize(horizontal: false, vertical: true)
                                            // Allow copying.
                                            .textSelection(.enabled)
                                    }
                                }
                            }
                            // The MeedyaMeta custom fields, in groups that open and close (D-317).
                            ForEach(document.meedyaMeta?.sections ?? []) { section in
                                DisclosureGroup(section.title) {
                                    VStack(alignment: .leading, spacing: 12) {
                                        ForEach(section.fields) { customRow($0) }
                                    }
                                    .padding(.top, 8)
                                }
                            }
                            // If the information came from TheTVDB, show the credit to TheTVDB.
                            if document.tvdbCredit == true {
                                // A link to TheTVDB's site.
                                Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
                                    .font(.caption)
                            }
                        }
                    }
                    // Make every row in this stack use the aligned label layout.
                    .labeledContentStyle(MetadataFieldLayout())
                    // Start at the leading edge, full width.
                    .frame(maxWidth: .infinity, alignment: .leading)
                    // 12 points of space around the details.
                    .padding(12)
                }
                // The details side may grow, but not narrower than 320 points.
                .frame(minWidth: 320, maxWidth: .infinity, maxHeight: .infinity)
            }
            // Fill the available space.
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // While a job runs at once (not a queue), nothing in the list or details can be changed.
            .disabled(workflow.metadataLocked)
            // Hint shown only while editing.
            if draft.editing {
                // Explains the one-item-per-line rule for genres and credits, and the file title.
                Text("Enter one genre or credit per line. File title is the embedded title.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            // A status line from the last metadata action.
            if !workflow.metadataStatus.isEmpty {
                // Show progress for a metadata job that is running on this tab.
                if workflow.running && !workflow.queueRunning && workflow.tab == .metadata {
                    // Fraction from the estimator, or 0 before it exists.
                    JobProgressView(title: "Metadata progress", fraction: workflow.estimator?.fraction ?? 0,
                                    estimator: workflow.estimator)
                }
                // The status text itself.
                Text(workflow.metadataStatus).font(.caption)
            }
            // After a failure, offer the Run Log: every failure message points to it ("See the Run Log"), whatever its first words
            // (a failed Look Up & Tag says "The metadata operation failed", which showed no log before).
            if workflow.metadataStatus.contains("See the Run Log") {
                // Collapsible section.
                DisclosureGroup("Run Log") {
                    // The log pane follows new output when followLog is on.
                    RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                        // Fixed height so the sheet does not grow.
                        .frame(height: 120)
                }
            }
            // The action buttons.
            HStack {
                // Editing mode buttons.
                if draft.editing {
                    // Cancel throws away every edit (resetEdits) and answers the Escape key.
                    Button("Cancel", action: draft.resetEdits).keyboardShortcut(.cancelAction)
                    // Push the other buttons to the right.
                    Spacer()
                    // Writes a new library package (a copy with the changes) and leaves the original alone.
                    Button("Export Library Package…") {
                        // Send the snapshot and the draft's edits to the workflow; replaceOriginal false means a separate output.
                        workflow.saveMetadata(document, fields: draft.fields, tracks: draft.tracks,
                                              trackProperties: draft.trackProperties,
                                              custom: draft.custom, marks: draft.marks, replaceOriginal: false)
                    }
                    // Nothing to export until something changed, and no saving at once beside a running queue.
                    .disabled(!draft.hasEdits || workflow.running)
                    // The same two ways of saving, kept in the queue (D-313).
                    Menu("Add to Queue") {
                        Button("Export Library Package…") {
                            workflow.queueMetadataSave(document, fields: draft.fields, tracks: draft.tracks,
                                                       trackProperties: draft.trackProperties,
                                              custom: draft.custom, marks: draft.marks, replaceOriginal: false)
                        }
                        Button("Replace Original…") {
                            workflow.queueMetadataSave(document, fields: draft.fields, tracks: draft.tracks,
                                                       trackProperties: draft.trackProperties,
                                              custom: draft.custom, marks: draft.marks, replaceOriginal: true)
                        }
                        .disabled(!document.replaceAllowed)
                    }
                    .fixedSize()
                    .disabled(!draft.hasEdits || !workflow.canChangeWaitingJobs)
                    .help(!workflow.canChangeWaitingJobs ? "Changes can be added to the queue while a queue runs, but not while another task works."
                          : "Keep these changes in the Queue tab to save later")
                    // Saves over the original file.
                    Button("Save Changes…") {
                        // Same edits, but replaceOriginal true: the old version goes to the Trash.
                        workflow.saveMetadata(document, fields: draft.fields, tracks: draft.tracks,
                                              trackProperties: draft.trackProperties,
                                              custom: draft.custom, marks: draft.marks, replaceOriginal: true)
                    }
                    // Return key presses this button.
                    .keyboardShortcut(.defaultAction)
                    // Needs edits, and the file must be one the worker allows to be replaced.
                    .disabled(!draft.hasEdits || !document.replaceAllowed || workflow.running)
                    // Tooltip tells what will happen, or why it cannot.
                    .help(workflow.running ? "Saving at once waits until the queue has finished. Use Add to Queue to keep the changes."
                          : document.replaceAllowed ? "Save at the original path and move the old version to Trash."
                          : "This file cannot be replaced. Export a library package instead.")
                // Not editing: viewing mode buttons.
                } else {
                    // Pick another file to inspect.
                    Button("Choose File…", action: workflow.chooseMetadataSource)
                    // Search catalogues and tag this file with what is found.
                    Button("Look Up & Tag…", action: workflow.searchAndTag)
                        // Not for files the worker says are read-only, and not while a queue runs (it works at once).
                        .disabled(document.readOnlyReason != nil || workflow.running)
                    // Queue the look-up and tag of several files at once (D-401).
                    LookUpSeveralButton(workflow: workflow)
                    // Open the chapter editor for this file, not for a remux.
                    Button("Chapters…") { if let source = workflow.metadataSource { workflow.showChapters(of: source, forRemux: false) } }
                        // Only for file types the chapter editor supports; disabled when no file is chosen or a queue runs.
                        .disabled(workflow.running || (workflow.metadataSource.map { !ChapterTarget.canEdit($0) } ?? true))
                        // The tooltip lists the formats.
                        .help("Edit this file's chapters without remuxing. Works for MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC and Ogg files.")
                    // Space between the left and right button groups.
                    Spacer()
                    // Say why a file is read-only.
                    if let reason = document.readOnlyReason {
                        // Small secondary text, at most three lines.
                        Text(reason).font(.caption).foregroundStyle(.secondary).lineLimit(3)
                    }
                    // Edit starts editing; it is the Return key's default action.
                    Button("Edit") { workflow.beginMetadataEditing() }.keyboardShortcut(.defaultAction)
                        // Leaving edit mode lets the claim go.
                        .onAppear { workflow.syncClaims() }
                        // Not available for read-only files.
                        .disabled(document.readOnlyReason != nil)
                }
            }
            // All buttons are disabled while a job runs at once; beside a queue, only the ones that start work are.
            .disabled(workflow.metadataLocked)
        }
        // Space around the whole sheet.
        .padding(16)
        // Fill the window.
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// This is the per-file options editor of the queue: it shows the batch defaults for one file and lets the person
/// override them for that file only. Inputs: the file, its inspection, the options being edited, and callbacks to apply
/// the options, preview the planned output name and save a typed name. The batch defaults are never changed from here.
/// Edits one file’s override without changing the batch defaults.
private struct QueueFileEditor: View {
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
            // No plan available.
            if outcomes == nil {
                // If a companion type is already on, the plan is missing; otherwise tell how to turn one on.
                Text(options.addALAC || options.addFLAC ? "The plan for this file is not available." : "Turn on Add ALAC Companions or Add FLAC Companions to see what each lossless track gets.")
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
                    // Show the HDR options only for video that is copied (not re-encoded), when the output is not audio-only, and when some video is not plain SDR.
                    if !options.isAudio && !inspection.copiesWhole(options.format) && inspection.videoHdr.contains(where: { $0.summary != "SDR" }) {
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
                                        available: { video.eligible.contains($0) },
                                        // Why a choice is not available, if it is not.
                                        reason: { video.reasons[$0] }, videos: [video],
                                        // Only show toggles that apply to this stream.
                                        showsApplicableChecksOnly: true)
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
                            // A note when a Dolby Vision conversion is skipped for this file, if any.
                            if let note = options.skippedDolbyVisionNote(for: inspection) {
                                // Small secondary text.
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            // The clash with embedded MKV captions is now one of the rules (.hdr), not a check here (#388).
                            // Check whether any of these four HDR conversions would clash with CEA closed captions, as the rules say.
                            if ["dv-from-hdr10plus", "dv-from-hdr10", "dv-to-81", "strip-dv", "strip-hdr10plus"]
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
    // Whether Settings allows more than one copy: Jobs > New Instance is shown only then (D-325).
    let allowsMoreCopies: Bool

    // The per-file options sheet is editing a listed file, so job commands wait for it to close.
    // True while any per-file sheet (options editor, trim, chapter editor) is open. Menu job commands use it to disable themselves.
    private var editing: Bool { workflow.editor != nil || workflow.trimming != nil || workflow.chapterTarget != nil }

    // The menu structure. CommandGroup(replacing:/after:) swaps or extends a standard macOS menu section; CommandMenu adds a new menu.
    var body: some Commands {
        // Replaces the standard File > New group with Open Files and Save Report.
        CommandGroup(replacing: .newItem) {
            // Command-O opens the file chooser for whichever tab is showing; disabled while a sheet is open.
            Button("Open Files…") { workflow.openForCurrentTab() }.keyboardShortcut("o").disabled(editing)
            // Shift-Command-O opens the Save from a Disc sheet (a disc in a drive, a disc image or a disc folder).
            Button("Open Disc or Disc Image…") { workflow.openDisc(nil) }
                .keyboardShortcut("o", modifiers: [.command, .shift]).disabled(editing)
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
            // Another, separate copy of the app (D-324), when Settings allows it.
            if allowsMoreCopies {
                Divider()
                Button("New Instance") { ThisCopy.openAnother() }.keyboardShortcut("n", modifiers: [.command, .option])
            }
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

/// The Metadata tab's button that puts the look-up and tag of several files in the queue, one row per file (D-401).
private struct LookUpSeveralButton: View {
    @ObservedObject var workflow: Workflow

    var body: some View {
        Button("Look Up & Tag Several Files…", action: workflow.queueLookups)
            // Jobs may be added while a queue runs, but not while a single task holds the app.
            .disabled(!workflow.canChangeWaitingJobs || workflow.inspecting)
            .help("Choose several files and add a look-up and tag job for each to the Queue. Each file is looked up in the catalogs ticked in Settings, "
                  + "and a tagged copy is saved in a new folder. The original is never changed.")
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
                // Copies the whole log to the clipboard, so it can be pasted into a report.
                Button("Copy") {
                    // Replace whatever is on the clipboard with the log text.
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(transcript, forType: .string)
                }
                // Nothing to copy while the log is empty.
                .disabled(transcript.isEmpty)
                // Tooltip.
                .help("Copy the whole Run Log")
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
                        Text(transcript.isEmpty ? "Output will appear here when a job starts." : transcript)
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
    // The Settings switch for the badges on the Properties tab; on unless switched off.
    @AppStorage(PropertiesSettings.badgesKey) private var showBadges = true
    // The video the Black Bars in This Video sheet is open for, or nil while it is closed (#618).
    @State private var blackBarsOpening: BlackBarsInVideoOpening?
    // Tracks whether macOS lets the app control System Events (needed for Sleep, Restart, Shut down).
    @ObservedObject private var automation = AutomationModel.shared
    // Connects the AppKit AppDelegate (quit handling, open-file events) to this SwiftUI app.
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    // Owns the one shared Workflow for the app's lifetime; @StateObject creates it once.
    // See https://developer.apple.com/documentation/swiftui/stateobject
    @StateObject private var workflow = Workflow.shared
    // Whether joining looks up catalogue titles online; off by default.
    @AppStorage(JoinLookup.key) private var joinLookup = false
    // Read here so that the New Instance menu command follows the setting at once.
    @AppStorage(InstanceSlots.settingKey) private var allowMoreCopies = false
    // Read here so that the Auro-3D lines follow the setting as soon as it changes.
    // Whether unchecked Auro-3D audio is protected (kept untouched); on by default.
    @AppStorage(AudioSettings.protectUncheckedKey) private var protectUnchecked = true

    // Runs once at launch.
    init() {
        // Moves preferences from the old app name's settings into the current ones, so users keep their choices.
        // Only copy 1 does it: it replaces the whole settings domain (D-326).
        if ThisCopy.number == 1 { AppIdentity.migratePreferences() }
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
            // Opens tool set-up. (Advanced… is now on each file's row and in its right-click menu.)
            Button("Set Up Tools…", action: workflow.setupTools)
                // Locked during a run or inspection so settings cannot change under a running job.
                .disabled(workflow.running || workflow.inspecting)
            // Opens the log folder; always available.
            Button("Open Logs", action: workflow.openLogs)
        }
    }

    /// Right-click actions for a listed file.
    /// Builds that file's context menu: properties, chapters, trim, metadata and Show in Finder.
    /// - Parameters:
    ///   - source: the listed input file that was right-clicked.
    ///   - joinTrim: given only by the Joining list: it opens that clip's own trim player. Remuxing's chapters, trim and
    ///     Advanced actions are then left out, because they would change a Remuxing file and not the clip.
    // @ViewBuilder lets the function body list several views without wrapping them (they become the context menu items).
    // See https://developer.apple.com/documentation/swiftui/view
    @ViewBuilder
    private func fileMenu(_ source: URL, joinTrim: (() -> Void)? = nil) -> some View {
        // Switches to the Properties tab for this file.
        Button("Show Properties") { workflow.showProperties(of: source) }
        // Joining: this clip's own trim player; the Remuxing actions below do not apply to a clip.
        if let joinTrim {
            // Same player as the scissors button on the clip's row.
            Button("Trim…", action: joinTrim).disabled(workflow.joinTabLocked)
        } else {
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
            Button("Use the File's Own Chapters Again") {
                let old = workflow.editedChapters[source]
                workflow.editedChapters[source] = nil
                workflow.chapterPictureChoice[source] = nil
                workflow.releaseChapterFolder(of: old)
            }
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
        // The same one-file question-by-question route as the row's Advanced… button.
        Button("Advanced…") { workflow.advanced(source) }
            // Not while running or inspecting, and only for video files.
            .disabled(!workflow.canAdvanced(source))
            // What it does and does not do.
            .help(AdvancedHelp.tooltip)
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
                    // Time/Frame picker. The Binding wraps the shared joinUnit: its setter calls Workflow.changeTrimUnit, which asks first when sections are typed, then clears both tabs' sections and stores the unit.
                    Picker("Trim by", selection: Binding(get: { workflow.joinUnit },
                                                         set: { workflow.changeTrimUnit(to: $0) })) {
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
                            // The "Web optimised" badge, when the file is an MP4/M4A/M4V/MOV (read-only; nothing is changed).
                            if let badge = workflow.inspections[source]?.webOptimised?.value {
                                // Same small badge as the Properties tab, with the tooltip and VoiceOver explanation.
                                FormatBadge(text: badge.text, explain: badge.explain).fixedSize()
                            }
                        }
                        // One-line summary of the options this file will use.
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
                        // Look up this file's planned output name in the dictionary built above; if-let skips the row when the file is not runnable yet (e.g. inspection pending or failed).
                        if let output = names[source] {
                            // Draws the planned output name (and any clash or rename warning) using the helper below.
                            outputName(of: source, output)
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
                                .help(note + ". A protected track is copied untouched, and no "
                                      + "lossy copy is made from it. See Settings, under Audio, "
                                      + "for tracks that cannot be checked.")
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
                            if let promise = ChapterPictureSettings.promise(document: edited, output: (workflow.overrides[source] ?? workflow.options).format,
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
                    // Flexible gap pushing the buttons to the right edge.
                    Spacer()
                    // Opens the trim sheet; RemuxTrimTarget wraps the file as a JoinClip, the same type Joining uses, so one trim player serves both.
                    Button("Trim…") { workflow.trimmingRemux = RemuxTrimTarget(clip: JoinClip(url: source)) }
                        // Disabled until inspected, while running or inspecting, or when the target format copies the file whole (copiesWhole), because a section cannot be cut from a whole-file copy.
                        .disabled(workflow.inspections[source] == nil || workflow.running || workflow.inspecting
                                  || workflow.inspections[source]?.copiesWhole(workflow.options.format) == true)
                        // Tooltip: the trim always produces a separate file and the sound is copied unchanged (no re-encode).
                        .help("Keep only a section of this file. The new file is always a separate one, and the sound is copied exactly.")
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Trim \(source.lastPathComponent) to a section")
                    // Opens the chapter editor for the chapters that will go into the new file (forRemux: true).
                    Button("Chapters…") { workflow.showChapters(of: source, forRemux: true) }
                        // Needs a finished inspection (chapters come from it) and an idle app.
                        .disabled(workflow.inspections[source] == nil || workflow.running || workflow.inspecting)
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Edit the chapters of the new file made from \(source.lastPathComponent)")
                    // Opens the per-file options sheet.
                    Button("Edit Options…") {
                        // Start the draft from this file's own overrides if it has any, else from a copy of the batch options (?? supplies the fallback).
                        workflow.draft = workflow.overrides[source] ?? workflow.options
                        // Showing the sheet is driven by setting editor to a selection for this file.
                        workflow.editor = QueueEditorSelection(source: source)
                    }
                    // Needs a finished inspection so the sheet knows the file's tracks.
                    .disabled(workflow.inspections[source] == nil)
                    // VoiceOver label naming the file.
                    .accessibilityLabel("Edit options for \(source.lastPathComponent)")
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
            // Inner space around the whole row.
            .padding(6)
            // Faint rounded panel background (.quaternary is a system hierarchy colour) separating one file's block from the next.
            .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
            // Makes the entire rectangle respond to right-click, not just its drawn content.
            .contentShape(Rectangle())
            // Right-click shows the per-file menu built by fileMenu.
            .contextMenu { fileMenu(source) }
            // Reports the first row's measured height up to ThreePartColumn (custom modifier), only for the first source, so the list never shrinks below one whole row.
            .measured(\.firstRow, if: source == workflow.sources.first)
        }
    }

    /// The shared options, and the jobs that stopped or are waiting, in the middle part that takes the remaining room.
    /// Middle part of the Remuxing column; the result builder (@ViewBuilder) lets it list several sibling views. Reads Workflow only.
    @ViewBuilder private var batchContent: some View {
        // Show the Batch Defaults box only when there are input files.
        if !workflow.sources.isEmpty {
            // GroupBox draws a titled panel (title comes from the label: closure at the end).
            GroupBox {
                // How many files have no personal override and so follow the batch defaults.
                let count = workflow.sources.count - workflow.overrides.count
                // Vertical stack inside the box.
                VStack(alignment: .leading, spacing: 8) {
                    // Plain count sentence for the user.
                    Text("\(count) of \(workflow.sources.count) input files use these defaults.")
                        // Caption size.
                        .font(.caption)
                        // Grey, secondary.
                        .foregroundStyle(.secondary)
                    // When either Dolby Vision conversion option is on (from HDR10+ or from HDR10)...
                    if workflow.options.hdr.dolbyVisionFromHDR10Plus || workflow.options.hdr.dolbyVisionFromHDR10 {
                        // ...explain that only suitable video tracks are converted.
                        Text("Dolby Vision is only added to eligible video tracks.")
                            // Caption size.
                            .font(.caption)
                            // Grey, secondary.
                            .foregroundStyle(.secondary)
                    }
                    // The shared option controls, bound two-way ($) to the batch options; the next lines pass what they need to explain what is possible.
                    QueueOptionControls(options: $workflow.options, mediaTypes: workflow.mediaTypes,
                                        // judge: decides which options are allowed for the whole batch; formats: output formats the batch can offer.
                                        judge: workflow.batchJudge(), formats: workflow.batchFormats,
                                        // Collect the HDR video tracks of every file that uses the batch defaults (files with overrides are skipped)...
                                        hdrVideos: workflow.sources.filter { workflow.overrides[$0] == nil }
                                            // ...flatMap joins the per-file arrays into one list; '?? []' treats a file with no inspection as having none.
                                            .flatMap { workflow.inspections[$0]?.videoHdr ?? [] },
                                        // The "Add Dolby Vision to" picker: shown only when a file using the defaults has two or more video tracks.
                                        addScopeOffer: workflow.batchAddScopeOffer())
                }
                // Stretch to the full width, left aligned.
                .frame(maxWidth: .infinity, alignment: .leading)
            } label: {
                // Box title in headline font.
                Text("Batch Defaults").font(.headline)
            }
            // Side margins.
            .padding(.horizontal, 16)
            // Small vertical margin.
            .padding(.vertical, 6)
        }
        // Jobs that stopped for review get their own section.
        if !workflow.stoppedReviews.isEmpty {
            // Thin separator line.
            Divider()
            // The list of stopped jobs (defined below).
            stoppedJobs
        }
        // Lookups that are being held (waiting on the user) get a section too.
        if !workflow.heldLookups.isEmpty {
            // Separator.
            Divider()
            // The held lookups list.
            heldLookups
        }
        // Show the queue when jobs wait or one is being processed (the running job stays in the list, without a remove button).
        if !workflow.pendingJobs.isEmpty || workflow.activeJob != nil {
            // Separator.
            Divider()
            // The middle part already scrolls, so the list takes the height of all its rows (#387, D-231) and the person
            // can drag the dividers to give it more room, instead of a fixed two-row window.
            // Expanded: list shows every row at full height instead of a short scrolling window.
            pendingQueue(expanded: true)
        }
    }

    // The whole left column: header, rows, batch box, controls and log, laid out by ThreePartColumn (a custom three-section split with draggable dividers).
    private var queueColumn: some View {
        // header and rows are closures that build the sections; rows is disabled while inspecting so nothing is edited mid-scan.
        ThreePartColumn(header: { inputHeader }, rows: { inputRows.disabled(workflow.inspecting) },
                        // batch part is likewise disabled while inspecting.
                        batch: { batchContent.disabled(workflow.inspecting) },
                        // The destination chooser and action buttons.
                        controls: { destinationAndActions },
                        // The log pane follows the newest output when followLog is on (two-way binding).
                        log: { RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog) })
        // Presents the trim sheet when trimmingRemux holds a target; the closure receives that target.
        .sheet(item: $workflow.trimmingRemux) { target in
            // The same player and start methods as Joining, with one clip; the output's own format decides
            // which exact starts are possible (D-154).
            // The file being trimmed.
            let source = target.clip.url
            // The trim player, the same view Joining uses.
            TrimPlayerView(
                // One clip, which is selected; unit is time or frames (shared setting).
                clips: [target.clip], selected: target.id, unit: workflow.joinUnit,
                // Output extension (lower case) decides which exact start methods are possible.
                destinationExtension: (workflow.overrides[source] ?? workflow.options).format.lowercased(),
                // values: closure the player calls to read the current start/end for a clip.
                values: { _ in
                    // Stored range for this file, or an empty ClipRange.
                    let range = workflow.remuxRanges[source] ?? ClipRange()
                    // Hand back start and end as a tuple.
                    return (range.start, range.end)
                },
                // apply: closure the player calls to store edited start and/or end.
                apply: { _, start, end in
                    // Only overwrite start when a new one is given (if-let on the optional); 'default:' creates an empty range first.
                    if let start { workflow.remuxRanges[source, default: ClipRange()].start = start }
                    // Same for end.
                    if let end { workflow.remuxRanges[source, default: ClipRange()].end = end }
                },
                // method: closure returning the chosen exact-start method, or empty text.
                method: { _ in workflow.remuxRanges[source]?.method ?? "" },
                // chooseMethod: stores the method the user picks.
                chooseMethod: { _, method in workflow.remuxRanges[source, default: ClipRange()].method = method },
                // done: closes the sheet by clearing the target.
                done: { workflow.trimmingRemux = nil })
            // Adds a help button for the Trim player guide page in the top right corner.
            .overlay(alignment: .topTrailing) { GuideButton(topic: "Trim player").padding(6) }
        }
    }

    // Destination chooser, progress and action buttons under the file list.
    private var destinationAndActions: some View {
        // Vertical stack with small gaps.
        VStack(alignment: .leading, spacing: 7) {
            // Row for the destination controls.
            HStack {
                // Label, small and grey.
                Text("New Job Destination").font(.caption).foregroundStyle(.secondary)
                // Switch: put output beside each source file, instead of one chosen folder.
                Toggle("Save in Same Folder as Source", isOn: $workflow.useSourceFolder)
                // Opens a folder chooser.
                Button("Choose Output Folder…", action: workflow.chooseOutputFolder)
                    // Off when saving beside the source, since the chosen folder would be ignored.
                    .disabled(workflow.useSourceFolder)
                // If a folder has been chosen, show where, and how much room it has (as Joining does).
                if let folder = workflow.outputFolder, !workflow.useSourceFolder {
                    // Its full path.
                    Text(folder.path)
                        // One line.
                        .lineLimit(1)
                        // Cut the middle so the start and the folder name both stay visible.
                        .truncationMode(.middle)
                        // Grey.
                        .foregroundStyle(.secondary)
                        // Hover shows the whole path.
                        .help(folder.path)
                    // Free space on that folder.
                    FreeSpaceLabel(folder: folder)
                } else if !workflow.useSourceFolder {
                    // No folder yet: say what happens, so a blank line is not a puzzle.
                    Text("No folder chosen. You will be asked when you start.")
                        // Caption size, grey.
                        .font(.caption).foregroundStyle(.secondary)
                }
            }

            // ViewThatFits picks the first child that fits the width: wide layout first, stacked layout if the window is narrow.
            ViewThatFits(in: .horizontal) {
                // Wide layout: status on the left, buttons on the right.
                HStack {
                    // Status text that does not shrink horizontally.
                    queueStatus.fixedSize(horizontal: true, vertical: false)
                    // Gap.
                    Spacer()
                    // Action buttons.
                    queueActions
                }
                // Narrow layout: same views stacked.
                VStack(alignment: .leading, spacing: 7) {
                    // Status.
                    queueStatus
                    // Buttons.
                    queueActions
                }
            }
            // Overall queue progress bar, shown while a job runs or progress is left over from a run.
            if workflow.activeJob != nil || workflow.progressValue > 0 {
                // Bar with its text label and 0 to 1 fraction.
                QueueOverallProgressView(label: workflow.progressLabel, fraction: workflow.progressValue)
            }
            // Per-job progress when a job is active.
            if let job = workflow.activeJob {
                // Title names the job; fraction is its completed part.
                JobProgressView(title: "Progress of \(job.name)", fraction: workflow.jobFraction,
                                // estimator gives time-remaining estimates; phase is what the job is doing now (copy, verify...).
                                estimator: workflow.estimator, phase: workflow.jobStatistics?.phase,
                                // queue: bytes for the whole queue, used to estimate across jobs.
                                queue: workflow.queueBytes)
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 9)
    }

    /// The jobs that have finished, each with its result, kept until Clear Finished is pressed (#404).
    private var finishedJobsList: some View {
        VStack(alignment: .leading, spacing: 4) {
            // Heading row.
            HStack {
                // Heading with count.
                Text("Finished Jobs · \(workflow.finishedJobs.count)").font(.headline)
                // Gap.
                Spacer()
                // Empties the finished list (does not delete any files).
                Button("Clear Finished", action: workflow.clearFinished)
                    // VoiceOver label.
                    .accessibilityLabel("Clear the finished jobs list")
            }
            // One entry per finished job; entries are Identifiable.
            ForEach(workflow.finishedJobs) { finished in
                // Top aligned row.
                HStack(alignment: .top) {
                    // Coloured badge for the job's result (done, failed, ...), fixed width so names line up.
                    JobStateBadge(state: finished.state).frame(width: 90, alignment: .leading)
                    // Name and note column.
                    VStack(alignment: .leading, spacing: 1) {
                        // Job name on one line, middle cut so the extension shows.
                        Text(finished.name).lineLimit(1).truncationMode(.middle)
                        // The result note (for example output size or reason), small and grey.
                        Text(finished.note).font(.caption).foregroundStyle(.secondary)
                    }
                    // Gap.
                    Spacer()
                    // A failed job can go back in the waiting list; nothing runs until Run Queue is pressed (D-378).
                    if workflow.failedJobShelf.canPutBack(row: finished.id) {
                        Button("Put Back in Queue") { workflow.putBackInQueue(row: finished.id) }
                            // Greyed out only when waiting jobs cannot be changed (a single job is running alone).
                            .disabled(!workflow.canChangeWaitingJobs)
                            .help("Add this job to the waiting list again, with the answers it was added with. Nothing runs until you press Run Queue.")
                            .accessibilityLabel("Put \(finished.name) back in the queue")
                    }
                }
                // VoiceOver reads each entry as one item instead of three pieces.
                .accessibilityElement(children: .combine)
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// Jobs that stopped after their copy for a detail that was not on the agreed list. The row offers Review….
    private var stoppedJobs: some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with count.
            Text("Stopped for review · \(workflow.stoppedReviews.count)").font(.headline)
            // Reassurance: stopped jobs saved no output and changed no original.
            Text("Nothing was saved and the originals are not changed. Review the details, then run the job again without them if you wish.")
                // Caption.
                .font(.caption)
                // Grey.
                .foregroundStyle(.secondary)
            // One row per stopped review.
            ForEach(workflow.stoppedReviews) { stopped in
                // Name on the left, buttons on the right.
                HStack {
                    // Job name, middle cut.
                    Text(stopped.job.name).lineLimit(1).truncationMode(.middle)
                    // Gap.
                    Spacer()
                    // Opens the review of the details that stopped the job.
                    Button("Review…") { workflow.review(stopped.id) }
                        // Not while another job runs.
                        .disabled(workflow.running)
                        // VoiceOver label naming the job.
                        .accessibilityLabel("Review the details that stopped \(stopped.job.name)")
                    // Button with an icon label (dismiss).
                    Button {
                        // Removes this review from the list.
                        workflow.dismissReview(stopped.id)
                    } label: {
                        // Icon for the dismiss button.
                        Image(systemName: "xmark.circle")
                    }
                    // Borderless so the icon looks like a plain symbol.
                    .buttonStyle(.borderless)
                    // VoiceOver label naming the job.
                    .accessibilityLabel("Remove \(stopped.job.name) from the stopped list")
                }
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// Files whose catalog lookup was not sure and was held for review: pick a match, search another name, or skip.
    private var heldLookups: some View {
        // Vertical stack: heading, explanation, then one row per held file.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with the count; the ternary picks singular or plural wording.
            Text("Needs review · \(workflow.heldLookups.count) \(workflow.heldLookups.count == 1 ? "file" : "files")")
                // Headline font.
                .font(.headline)
            // Explanation: these files were finished with their existing tags because the catalog (online database) match was uncertain; adjacent literals are joined with +.
            Text("These files were finished with the tags they already had, because the catalog lookup was not sure. "
                 + "Resolve opens the file in Metadata, where you can pick a match, search another name or enter an ID.")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
            // One row per held lookup (HeldLookup is Identifiable).
            ForEach(workflow.heldLookups) { held in
                // Row: description on the left, buttons on the right.
                HStack {
                    // File name and reason column.
                    VStack(alignment: .leading, spacing: 1) {
                        // File name, one line, middle cut.
                        Text(held.file).lineLimit(1).truncationMode(.middle)
                        // Why the lookup was held (for example several close matches), small and grey.
                        Text(held.reason).font(.caption).foregroundStyle(.secondary)
                    }
                    // Gap pushing the buttons right.
                    Spacer()
                    // Opens the file in the Metadata tab so the user can pick a match.
                    Button("Resolve…") { workflow.resolveHeld(held) }
                        // Not while a job runs, because the Metadata tab would compete with it.
                        .disabled(workflow.running)
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Resolve the catalog lookup for \(held.file)")
                    // Skip drops the entry and keeps the tags the file already has.
                    Button("Skip") { workflow.dismissHeld(held.id) }
                        // VoiceOver label naming the file.
                        .accessibilityLabel("Skip the catalog lookup for \(held.file)")
                }
            }
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    /// The name a file in the list will be saved under, editable unless it replaces its original.
    /// Parameters: source is the listed input file; output is its planned output (name, extension, errors, and whether it replaces the original). Shows fixed text for replacements, or an editable name field otherwise.
    @ViewBuilder private func outputName(of source: URL, _ output: PlannedOutput) -> some View {
        // When the output replaces the original, the name cannot be edited, so show it as plain text.
        if output.replaces {
            // States the name that will replace the original.
            Text("Replaces the original: \(output.plan.name)")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
                // One line.
                .lineLimit(1)
                // Middle cut so the extension shows.
                .truncationMode(.middle)
            // Show each planning error (such as an invalid or clashing name) with a warning icon; id: \.self uses the text as identity.
            ForEach(output.plan.errors, id: \.self) { Label($0, systemImage: "exclamationmark.triangle").font(.caption) }
        } else {
            // Otherwise show an editable name field.
            OutputNameField(subject: source.lastPathComponent,
                            // typed is a hand-made Binding to the custom name stored per source (nil means use the default name).
                            typed: Binding(get: { workflow.customNames[source] },
                                           set: { workflow.customNames[source] = $0 }),
                            // defaultStem is the default name without extension; plan validates the typed name; fileExtension is appended.
                            defaultStem: output.defaultStem, plan: output.plan, fileExtension: output.fileExtension)
                // Not while inspecting.
                .disabled(workflow.inspecting)
        }
    }

    /// Show waiting jobs with each job’s saved settings and removal action.
    /// Parameter expanded: true lets the list take the height of all rows; false shows a short window of one or two rows (see the frame below).
    private func pendingQueue(expanded: Bool = false) -> some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 4) {
            // Heading with how many jobs wait.
            Text("Queued Jobs · \(workflow.pendingJobs.count) waiting" + (workflow.activeJob == nil ? "" : ", 1 processing"))
                // Headline font.
                .font(.headline)
            // Reminder that options are saved at the moment of queueing.
            Text("Each job keeps the options it had when queued.")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
            // Scrolls when there are more jobs than the window shows.
            ScrollView {
                // Lazy: rows are only built when they scroll into view, so long queues stay fast.
                LazyVStack(alignment: .leading, spacing: 4) {
                    // The job being processed now stays first in the list. It cannot be removed, edited or moved: it shows a
                    // "Processing…" badge in place of the buttons. Stop (above) is the way to end it.
                    if let running = workflow.activeJob {
                        HStack {
                            JobStateBadge(state: .running).frame(width: 90, alignment: .leading)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(running.rowTitle).lineLimit(1).truncationMode(.middle)
                                    .accessibilityLabel(running.spokenTitle)
                                Text(running.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .help("Being processed now. Use Stop to end it.")
                            Spacer()
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityHint("Being processed now; it cannot be removed")
                    }
                    // One row per waiting job.
                    ForEach(workflow.pendingJobs) { job in
                        // Row.
                        HStack {
                            // Fixed-width Waiting badge, so names line up with the finished list.
                            JobStateBadge(state: .waiting).frame(width: 90, alignment: .leading)
                            // Name and settings column.
                            VStack(alignment: .leading, spacing: 2) {
                                // 'source name → output name', one line, middle cut.
                                Text(job.rowTitle).lineLimit(1).truncationMode(.middle)
                                    // VoiceOver reads it in words, since the arrow symbol is not spoken well.
                                    .accessibilityLabel(job.spokenTitle)
                                // Short summary of the settings stored with this job.
                                Text(job.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            // Tooltip shows the full source path, output name and settings.
                            .help(job.inputs.map { $0.path.hasPrefix(FileFacts.volumeToken) ? DiscRules.shownName(ofInput: $0.path) : $0.path }.joined(separator: "\n") + "\nSaved as " + job.outputName + "\n" + job.settingsSummary)
                            // Gap.
                            Spacer()
                            // Back to its tab (locked while a run is active), up and down (the running job stays first).
                            if job.jobKind != .iamfCopy && job.jobKind != .lookupTag && job.jobKind != .discSave {
                                Button { workflow.editPendingJob(job.id) } label: { Image(systemName: "pencil") }
                                    .buttonStyle(.borderless)
                                    .help("Take this job back to its tab to change it")
                                    .accessibilityLabel("Edit \(job.name)")
                                    .disabled(workflow.running || workflow.inspecting)
                            }
                            Button { workflow.movePendingJob(job.id, by: -1) } label: { Image(systemName: "arrow.up") }
                                .buttonStyle(.borderless)
                                .help("Move up")
                                .accessibilityLabel("Move \(job.name) up")
                                .disabled(!workflow.canMovePendingJob(job.id, by: -1))
                            Button { workflow.movePendingJob(job.id, by: 1) } label: { Image(systemName: "arrow.down") }
                                .buttonStyle(.borderless)
                                .help("Move down")
                                .accessibilityLabel("Move \(job.name) down")
                                .disabled(!workflow.canMovePendingJob(job.id, by: 1))
                            // Button with an icon label.
                            Button {
                                // Removes the job from the queue (the source file is untouched).
                                workflow.removePendingJob(job.id)
                            } label: {
                                // Minus-in-circle icon.
                                Image(systemName: "minus.circle")
                            }
                            // Borderless so only the icon shows.
                            .buttonStyle(.borderless)
                            // VoiceOver label naming the job.
                            .accessibilityLabel("Remove \(job.name) from queue")
                            // A waiting job may be removed while a queue runs; only the job that is running cannot.
                            .disabled(!workflow.canChangeWaitingJobs)
                        }
                    }
                }
            }
            // Window height: nil (natural height) when expanded; otherwise 31 points for one job or 66 for several.
            .frame(height: expanded ? nil : workflow.pendingJobs.count == 1 ? 31 : 66)
            // VoiceOver label for the scrolling list.
            .accessibilityLabel("Waiting jobs")
        }
        // Side margins.
        .padding(.horizontal, 16)
        // Vertical margin.
        .padding(.vertical, 7)
    }

    // Gives the main action button its prominent look: the new glass style on macOS 26 and later, the bordered prominent style on earlier systems.
    /// Apply the shared appearance and sizing to the main workflow action.
    /// Parameter button: the already built button to style. Returns the styled button.
    @ViewBuilder
    private func primaryWorkflowButton(_ button: Button<Text>) -> some View {
        // Compile-time check: only compilers from Swift 6.2 know .glassProminent, so older toolchains skip that code entirely.
        #if compiler(>=6.2)
        // Runtime check: use the glass style only on macOS 26 or later; older macOS falls through to else.
        if #available(macOS 26.0, *) {
            // Glass prominent style (macOS 26+).
            button.buttonStyle(.glassProminent)
        } else {
            // Older macOS: ordinary prominent style.
            button.buttonStyle(.borderedProminent)
        }
        // Branch used when compiled with an older toolchain.
        #else
        // Ordinary prominent style.
        button.buttonStyle(.borderedProminent)
        #endif
    }

    // Builds a two-way Binding to one text field (start or end) of a clip's trim range in the join list. Parameters: clip is the join clip's id; field is a key path naming which String property of ClipRange (start or end) to use. Returns a Binding the text field reads and writes.
    private func joinTime(_ clip: UUID, _ field: WritableKeyPath<ClipRange, String>) -> Binding<String> {
        // Getter: reads the field from the stored range, or from a blank ClipRange when none exists yet; [keyPath: field] reads through the key path.
        Binding(get: { (workflow.joinRanges[clip] ?? ClipRange())[keyPath: field] },
                // Setter: writes the typed text, creating an empty range first ('default:'), so a field never needs the dictionary entry to exist beforehand.
                set: { workflow.joinRanges[clip, default: ClipRange()][keyPath: field] = $0 })
    }

    /// The right-click list of a clip's lossless audio tracks, to choose which are treated as Auro-3D.
    /// Parameter entry: the join clip being right-clicked. Returns a submenu whose items mark which lossless audio tracks to treat as Auro-3D (a 3D audio format carried inside ordinary tracks and easily damaged by lossy re-encoding, so it is protected).
    private func auroMenu(_ entry: JoinClip) -> some View {
        // Submenu with this title.
        Menu("Treat as Auro-3D") {
            // The tracks read from this clip, or nil when none have been read yet.
            if let tracks = workflow.joinAuroTracks[entry.url] {
                // Only tracks that could carry Auro-3D (lossless ones) are offered; \.selectable is a key-path shorthand for { $0.selectable }.
                let selectable = tracks.filter(\.selectable)
                // If none qualify...
                if selectable.isEmpty {
                    // ...say why the list is empty.
                    Text("No TrueHD, DTS-HD MA, FLAC, ALAC or 24-bit PCM track")
                }
                // One toggle per selectable track.
                ForEach(selectable) { track in
                    // True when inspection detected Auro-3D in this track by itself.
                    let detected = workflow.auroDetected(entry.url).contains(track.index)
                    // True when this clip (or this track) could not be checked, for example because decoding failed.
                    let unchecked = workflow.auroUnchecked.contains(entry.url)
                        || workflow.auroNotChecked(entry.url).contains(track.index)
                    // Label suffix: detected, or recognised from the name, else unchecked wording that depends on the setting that protects unchecked tracks.
                    let suffix = detected ? " (detected)" : track.named ? " (recognised from its name)"
                        : !unchecked ? "" : protectUnchecked ? " (not checked, protected)" : " (not checked)"
                    // Toggle shows the label plus suffix; its Binding is made by hand below.
                    Toggle(track.label + suffix, isOn: Binding(
                        // On when detected, named as Auro-3D, or manually chosen.
                        get: { detected || track.named || workflow.joinAuro[entry.id]?[track.index] != nil },
                        // Setter records the user's manual choice.
                        set: { workflow.setAuro($0, track: track, clip: entry.id) }))
                    // Detected or named tracks are locked on: the user cannot turn off protection that was found.
                    .disabled(detected || track.named)
                }
                // Offer a retry when some tracks could not be checked.
                if workflow.auroUnchecked.contains(entry.url) || !workflow.auroNotChecked(entry.url).isEmpty {
                    // Re-runs the Auro-3D check for this clip.
                    Button("Check for Auro-3D Again") { workflow.detectAuroAgain(entry.url) }
                }
            // No tracks and the read failed: say so and offer a retry.
            } else if workflow.joinAuroUnread.contains(entry.url) {
                // Message.
                Text("The tracks could not be read")
                // Reads the tracks again.
                Button("Read Tracks Again") { workflow.readAuroTracks([entry.url]) }
            // Otherwise the read is still under way.
            } else {
                // Waiting message.
                Text("Reading tracks…")
            }
        }
    }

    /// Changing between time and frame entry asks first, then clears typed values in both tabs, which would otherwise change meaning.
    /// Binding for the Time/Frame choice in Joining.
    private var joinUnitChoice: Binding<String> {
        // Getter returns the stored unit.
        Binding(get: { workflow.joinUnit },
                // Setter: the shared Workflow.changeTrimUnit asks first when sections are typed, then clears both tabs' sections and saves the unit.
                set: { workflow.changeTrimUnit(to: $0) })
    }

    /// Scrolls as a whole when the window is shorter than its controls and the list's minimum need (D-185).
    /// The Joining tab; wraps the content so it scrolls when the window is too short for the controls plus the list's minimum height of 660 points.
    private var joiningPane: some View {
        // Builds the content inside ScrollsWhenCramped.
        ScrollsWhenCramped(minimumHeight: 660) { joiningContent }
    }

    // The Joining tab body: toolbar, clip list with times, and the controls below. The next lines build the toolbar row.
    private var joiningContent: some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 10) {
            // Toolbar row.
            HStack {
                // Opens a chooser for clips to join.
                Button("Add Clips…", action: workflow.addJoinClips)
                // Moves the selected clip one place up; icon-only button.
                Button { workflow.moveJoinClip(by: -1) } label: { Image(systemName: "arrow.up") }
                    // Disabled when it cannot move (already first, or nothing selected).
                    .disabled(!workflow.canMoveJoinClip(by: -1))
                    // Tooltip.
                    .help("Move selected clip up")
                    // VoiceOver label.
                    .accessibilityLabel("Move selected clip up")
                // Moves the selected clip one place down.
                Button { workflow.moveJoinClip(by: 1) } label: { Image(systemName: "arrow.down") }
                    // Disabled when already last or nothing selected.
                    .disabled(!workflow.canMoveJoinClip(by: 1))
                    // Tooltip.
                    .help("Move selected clip down")
                    // VoiceOver label.
                    .accessibilityLabel("Move selected clip down")
                // Removes the selected clip; disabled with no selection.
                Button("Remove", action: workflow.removeJoinClip).disabled(workflow.joinSelection == nil)
                // Empties the clip list; disabled when it is already empty.
                Button("Clear Clips", action: workflow.clearJoinClips).disabled(workflow.joinSources.isEmpty)
                // Gap.
                Spacer()
                // Opens tool set-up.
                Button("Set Up Tools…", action: workflow.setupTools)
                    // Locked while running or inspecting.
                    .disabled(workflow.running || workflow.inspecting)
            }
            // The toolbar is locked while a join is running.
            .disabled(workflow.joinTabLocked)
            // The clip list; selection is bound to the selected clip id.
            List(selection: $workflow.joinSelection) {
                // One row per clip with its position; enumerated() supplies the index and id: \.element.id uses the clip's id for identity.
                ForEach(Array(workflow.joinList.enumerated()), id: \.element.id) { index, entry in
                    // URL of the clip file.
                    let clip = entry.url
                    // Row layout.
                    HStack {
                        // Position number (1-based) in a monospaced-digit font so numbers align.
                        Text("\(index + 1).").monospacedDigit().foregroundStyle(.secondary)
                        // Name and detail column.
                        VStack(alignment: .leading) {
                            // File name, one line.
                            Text(clip.lastPathComponent).lineLimit(1)
                            // The folder the clip is in (path without the file name).
                            Text(clip.deletingLastPathComponent().path)
                                // Small, grey, one line...
                                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                // ...middle cut.
                                .truncationMode(.middle)
                            // The "Web optimised" badge for this clip, when it applies (read-only; nothing is changed).
                            if let badge = workflow.joinWebOptimised[clip] {
                                // Same small badge as the Properties tab, with the tooltip and VoiceOver explanation.
                                FormatBadge(text: badge.text, explain: badge.explain)
                            }
                            // Auro-3D note for this clip (what is protected), or nil.
                            if let note = workflow.auroNote(entry) {
                                // Lock-shield icon with the note.
                                Label(note, systemImage: "lock.shield")
                                    // Caption size.
                                    .font(.caption)
                                    // Allow wrapping to several lines instead of cutting.
                                    .fixedSize(horizontal: false, vertical: true)
                                    // Tooltip: protected tracks are copied unchanged or only converted to same-rate 24-bit PCM from a lossless source.
                                    .help("These tracks are copied untouched, or converted only to same-rate "
                                          + "24-bit PCM from a lossless source")
                            }
                            // Note on tracks that could not be checked, or nil; protectUnchecked chooses the wording.
                            if let note = workflow.auroCheckNote(entry, protects: protectUnchecked) {
                                // The note, small and grey.
                                Text(note).font(.caption).foregroundStyle(.secondary)
                                    // Allow wrapping.
                                    .fixedSize(horizontal: false, vertical: true)
                                    // Tooltip text differs depending on the 'protect unchecked' setting.
                                    .help(protectUnchecked
                                          ? "A track that cannot be checked is copied untouched or turned into "
                                            + "24-bit PCM only. To change this, see Settings, under Audio"
                                          : "A track that cannot be checked is protected only if its name says "
                                            + "Auro-3D or you choose it by right-clicking the clip")
                            }
                            // A note about how the join will start this clip (for example an adjusted start point), or nil.
                            if let note = workflow.joinStartNotes[entry.id] {
                                // The note, small and grey.
                                Text(note).font(.caption).foregroundStyle(.secondary)
                                    // Allow wrapping.
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        // Gap.
                        Spacer()
                        // Scissors button opening the trim player for this clip.
                        Button {
                            // Selects the clip so the player opens on it.
                            workflow.joinSelection = entry.id
                            // Setting trimming shows the sheet (see .sheet below).
                            workflow.trimming = TrimTarget(id: entry.id)
                        // Scissors icon.
                        } label: { Image(systemName: "scissors") }
                        // Tooltip.
                        .help("Play this clip and set its start and end")
                        // VoiceOver label.
                        .accessibilityLabel("Preview and trim \(clip.lastPathComponent)")
                        // Start time (or frame) field bound by joinTime to this clip's range.
                        TextField("Start", text: joinTime(entry.id, \.start),
                                  // Placeholder text: first frame number 1 in frame mode, zero time in time mode (hours:minutes:seconds with nine decimals).
                                  prompt: Text(workflow.joinUnit == "frames" ? "1" : "0:00:00.000000000"))
                            // Hide the built-in label; the placeholder and VoiceOver label are enough.
                            .labelsHidden()
                            // Fixed width.
                            .frame(width: 150)
                            // VoiceOver label.
                            .accessibilityLabel("Start for \(clip.lastPathComponent)")
                        // The word 'to' between the fields.
                        Text("to").foregroundStyle(.secondary)
                        // End field bound to the clip's end value.
                        TextField("End", text: joinTime(entry.id, \.end),
                                  // Placeholder: last frame in frame mode, end of clip in time mode (blank means no end limit).
                                  prompt: Text(workflow.joinUnit == "frames" ? "Last frame" : "End of clip"))
                            // Hide label.
                            .labelsHidden()
                            // Fixed width.
                            .frame(width: 150)
                            // VoiceOver label.
                            .accessibilityLabel("End for \(clip.lastPathComponent)")
                    }
                    // Row locked during a join.
                    .disabled(workflow.joinTabLocked)
                    // Right-click menu for this clip.
                    .contextMenu {
                        // Appends another copy of this clip at the end of the list.
                        Button("Use Again at End of List") { workflow.repeatJoinClip(entry.id) }
                        // Auro-3D submenu.
                        auroMenu(entry)
                        // Separator.
                        Divider()
                        // The file menu of Remuxing (properties, metadata, Finder), with this clip's own trim in place of Remuxing's actions.
                        fileMenu(clip) {
                            // Selects the clip so the player opens on it, then shows the trim player (as the scissors button does).
                            workflow.joinSelection = entry.id
                            workflow.trimming = TrimTarget(id: entry.id)
                        }
                    }
                    // Tag ties the row to the list selection.
                    .tag(entry.id)
                }
                // Dragging rows reorders clips; $0 is the source offsets and $1 the destination.
                .onMove { workflow.moveJoinClips(from: $0, to: $1) }
                // Reordering is off during a join.
                .moveDisabled(workflow.joinTabLocked)
            }
            // List never shrinks below 120 points; the Delete key (next modifier) removes the selected clip unless a join is running.
            .frame(minHeight: 120)
            .onDeleteCommand { if !workflow.joinTabLocked { workflow.removeJoinClip() } }
            // Presents the trim player as a sheet when a clip is being trimmed.
            .sheet(item: $workflow.trimming) { target in
                // The same player as Remuxing, but with all clips.
                TrimPlayerView(
                    // clips: whole list; selected: the clip opened; unit: time or frames.
                    clips: workflow.joinList, selected: target.id, unit: workflow.joinUnit,
                    // The join output format decides which exact start methods are possible.
                    destinationExtension: workflow.joinFormat,
                    // values: current start/end of a clip.
                    values: { clip in
                        // Stored range or a blank one.
                        let range = workflow.joinRanges[clip] ?? ClipRange()
                        // Return as tuple.
                        return (range.start, range.end)
                    },
                    // apply: stores a start and/or end the user set.
                    apply: { clip, start, end in
                        // Only overwrite start if one was given.
                        if let start { workflow.joinRanges[clip, default: ClipRange()].start = start }
                        // Only overwrite end if one was given.
                        if let end { workflow.joinRanges[clip, default: ClipRange()].end = end }
                    },
                    // method: the exact-start method chosen for a clip, or empty.
                    method: { workflow.joinRanges[$0]?.method ?? "" },
                    // chooseMethod: stores the method choice.
                    chooseMethod: { clip, method in workflow.joinRanges[clip, default: ClipRange()].method = method },
                    // done: close the sheet.
                    done: { workflow.trimming = nil })
                // Guide button for the Trim player page, top right.
                .overlay(alignment: .topTrailing) { GuideButton(topic: "Trim player").padding(6) }
            }
            // Overlay drawn on top of the list.
            .overlay {
                // When there are no clips...
                if workflow.joinSources.isEmpty {
                    // ...show the hint listing the file types that can be joined.
                    Text("Drop MKV, MP4, M4V or MOV clips, television recordings (TS, M2TS, MTS) or DVD and camcorder files (VOB, MPG, MOD, TOD) here, or click Add Clips.")
                        // Grey.
                        .foregroundStyle(.secondary)
                        // Lets clicks and drops pass through the hint to the list.
                        .allowsHitTesting(false)
                }
            }
            // Second overlay for drag feedback.
            .overlay {
                // Only while a drag hovers and no join runs...
                if workflow.dropTargeted && !workflow.joinTabLocked {
                    // ...draw an accent-colour outline around the list.
                    RoundedRectangle(cornerRadius: 6).strokeBorder(Color.accentColor, lineWidth: 2)
                        // Lets clicks pass through.
                        .allowsHitTesting(false)
                }
            }
            // Row: unit choice on the left, trim buttons on the right.
            HStack {
                // Segmented choice between times and frame numbers; joinUnitChoice asks, then clears typed values in both tabs when changed.
                Picker("Start and end by", selection: joinUnitChoice) {
                    // Stored value 'time'.
                    Text("Time").tag("time")
                    // Stored value 'frames'.
                    Text("Frame").tag("frames")
                }
                // Shown as a segmented control.
                .pickerStyle(.segmented)
                // Keeps the control compact.
                .frame(maxWidth: 260)
                // Locked during a join.
                .disabled(workflow.joinTabLocked)
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // Opens the trim player on the selected clip.
                Button("Preview and Trim…") {
                    // If a clip is selected, setting trimming to its id shows the sheet; with nothing selected nothing happens.
                    if let clip = workflow.joinSelection { workflow.trimming = TrimTarget(id: clip) }
                }
                // Command-T shortcut (the tooltip says so).
                .keyboardShortcut("t")
                // Needs a selected clip and no join running.
                .disabled(workflow.joinSelection == nil || workflow.joinTabLocked)
                // Tooltip shown when the pointer rests on the control.
                .help("Play the selected clip and set its start and end (Command-T)")
                // Appends a second copy of the selected clip, so another section of the same file can be used.
                Button("Use Again") {
                    // Copies the selected clip to the end of the list.
                    if let clip = workflow.joinSelection { workflow.repeatJoinClip(clip) }
                }
                // Needs a selection.
                .disabled(workflow.joinSelection == nil)
                // Tooltip shown when the pointer rests on the control.
                .help("Add the selected clip's file again at the end, to use another section of it")
                // Also locked during a join (a second .disabled modifier: the button is disabled if either condition holds).
                .disabled(workflow.joinTabLocked)
            }
            // Help text under the clip list; its wording switches on the unit (frames are counted from 1 and the end frame is included; times accept seconds, mm:ss or hh:mm:ss to the nanosecond). It also explains the start rules: video is copied; in MKV an HEVC start between keyframes can be exact by re-encoding only up to the next keyframe, in MP4/MOV many such starts are exact with earlier pictures hidden (edit list), otherwise a start moves back to a keyframe.
            Text("Blank uses the very start and very end of a clip. "
                 + (workflow.joinUnit == "frames" ? "Frames count from 1, and the end frame is included. "
                                                  : "Enter seconds, mm:ss or hh:mm:ss, to the nanosecond (up to nine decimal places). ")
                 + "Video is copied, with one exception: in MKV, an HEVC start between keyframes can be exact by "
                 + "re-compressing the frames up to the next keyframe without any loss. In MP4 and MOV most starts "
                 + "between keyframes are exact, with the pictures before them hidden. Otherwise a start moves back to "
                 + "a keyframe. An end is exact where the video allows. "
                 + "Drag clips to change their order.")
                // Caption-size text in grey (secondary), because it is supporting help.
                .font(.caption).foregroundStyle(.secondary)
            // Row: output format, catalog lookup, buttons.
            HStack {
                // Output container choice for the joined file.
                Picker("Output", selection: $workflow.joinFormat) {
                    // Matroska.
                    Text("MKV").tag("mkv")
                    // MP4.
                    Text("MP4").tag("mp4")
                    // QuickTime MOV.
                    Text("MOV").tag("mov")
                }
                // Draw the picker as a segmented control (a row of joined buttons).
                .pickerStyle(.segmented)
                // Shrink-wraps the control to its natural size instead of stretching.
                .fixedSize()
                // Locked during a join.
                .disabled(workflow.joinTabLocked)
                // Switch: tag the joined file from online catalogs; the value is kept in joinLookup (a stored property of this view).
                Toggle("Look Up Catalog Metadata", isOn: $joinLookup)
                    // Locked during a join.
                    .disabled(workflow.joinTabLocked)
                    // Tooltip: tags go only into the joined file, never into the sources.
                    .help("Tag the joined file from the catalogs chosen in Settings, under Catalogs. Tags go into the joined file only.")
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // Stop button while a join is running; otherwise the join can wait in the queue (D-313).
                if workflow.joining {
                    stopButton
                } else {
                    Button("Add to Queue", action: workflow.addJoinToQueue)
                        .disabled(!workflow.canChangeWaitingJobs || workflow.joinChecking || workflow.inspecting
                                  || workflow.joinSources.isEmpty
                                  || workflow.joinOrderProblem != nil || !workflow.joinNameUsable)
                        .help("Ask the same questions as Join Clips, then keep the join in the Queue tab to run later")
                }
                // Starts the join; primaryWorkflowButton gives it the prominent look.
                primaryWorkflowButton(Button("Join Clips", action: workflow.joinClips))
                    // Disabled while anything runs or inspects, with no clips, with a clip-order problem, or when the output name is not usable.
                    .disabled(workflow.running || workflow.inspecting || workflow.joinSources.isEmpty
                              || workflow.joinOrderProblem != nil || !workflow.joinNameUsable)
            }
            // Row showing where the joined file is saved.
            HStack {
                // Label.
                Text("Save to").font(.caption).foregroundStyle(.secondary)
                // The chosen folder, or text saying the first clip's folder is used.
                Text(workflow.joinSaveFolder?.path ?? "The first clip's folder")
                    // Caption size.
                    .font(.caption)
                    // One line.
                    .lineLimit(1)
                    // Middle cut.
                    .truncationMode(.middle)
                    // Tooltip: the full path, or empty when no folder is chosen.
                    .help(workflow.joinSaveFolder?.path ?? "")
                // Shows free space on the chosen folder.
                FreeSpaceLabel(folder: workflow.joinSaveFolder)
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // Opens a folder chooser.
                Button("Choose Folder…", action: workflow.chooseJoinFolder)
                // Offer the way back only when a folder was chosen.
                if workflow.joinFolder != nil {
                    // Clears the choice, so the output goes beside the first clip.
                    Button("Beside First Clip") { workflow.joinFolder = nil }
                }
            }
            // Folder choice locked during a join.
            .disabled(workflow.joinTabLocked)
            // Why "Add to Queue" is greyed while something else runs.
            if !workflow.canChangeWaitingJobs && !workflow.joining {
                Text("A join can be added to the queue while a queue runs, but not while another task works.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            // While joining, show a job progress view.
            if workflow.joining {
                // Title, fraction done, and estimator for remaining time.
                JobProgressView(title: "Join progress", fraction: workflow.progressValue, estimator: workflow.estimator)
            // After a finished join, show a static bar with percent.
            } else if workflow.joinedFile != nil {
                // Horizontal stack that lays its children out left to right.
                HStack {
                    // Progress bar with VoiceOver label.
                    ProgressView(value: workflow.progressValue).accessibilityLabel("Join progress")
                    // Percent text with no decimals, in monospaced digits.
                    Text(workflow.progressValue, format: .percent.precision(.fractionLength(0))).font(.callout.monospacedDigit())
                }
            }
            // While joining, show the name being written.
            if let running = workflow.joiningName {
                // Message.
                Text("Saving as \(running)").font(.caption).foregroundStyle(.secondary)
                    // One line, middle cut, selectable.
                    .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            // Otherwise show the editable name for the planned join output, when a plan exists.
            } else if let output = workflow.plannedJoin() {
                // Name field; typed is the user's own text (empty means default).
                OutputNameField(subject: "the joined file", typed: $workflow.joinTypedName,
                                // defaultStem, plan (validation) and fileExtension come from the planned output.
                                defaultStem: output.defaultStem, plan: output.plan, fileExtension: output.fileExtension)
            }
            // If the clip order breaks a rule (for example mixed incompatible files), show the problem in red.
            if let problem = workflow.joinOrderProblem {
                // The problem text.
                Text(problem).font(.caption).foregroundStyle(.red)
            }
            // Extra information lines about the join (such as adjusted start points), one per line.
            ForEach(workflow.joinInformation, id: \.self) { line in
                // Small grey wrapping text.
                Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            // Status row.
            HStack {
                // Status text.
                Text(workflow.status).font(.caption)
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // After a join, offer buttons for the finished file.
                if let joined = workflow.joinedFile {
                    // Reveals it in Finder.
                    Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([joined]) }
                    // Sends it to the Remuxing input list.
                    Button("Add Output to Remuxing", action: workflow.useJoinedFile)
                        // Not while busy.
                        .disabled(workflow.running || workflow.inspecting)
                        // Tooltip shown when the pointer rests on the control.
                        .help("Add the joined file to the existing Remuxing input list")
                }
            }
            // Thin dividing line between sections.
            Divider()
            // Log of the run; follows the newest output.
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                // Fixed height 130 points.
                .frame(height: 130)
        }
        // Margin around the whole tab.
        .padding(16)
    }

    /// The grouped Properties view, or one tool's own report, for the selected file.
    /// Properties tab; scrolls when the window is shorter than 440 points of content.
    private var propertiesPane: some View {
        // Builds the content inside the scrolling wrapper.
        ScrollsWhenCramped(minimumHeight: 440) { propertiesContent }
    }

    // Properties tab body: file chooser, report controls, measurement options, status, and the report itself.
    private var propertiesContent: some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 12) {
            // Top row: chooser and report buttons.
            HStack {
                // Opens a file chooser for the file to inspect.
                Button("Choose File…", action: workflow.choosePropertiesSource)
                // Menu of other files already known to the app.
                Menu("Switch File") {
                    // One entry per known file.
                    ForEach(workflow.knownFiles, id: \.self) { file in
                        // Button whose label closure shows a tick for the current file.
                        Button {
                            // Switches the Properties view to that file.
                            workflow.showProperties(of: file)
                        } label: {
                            // Current file gets a checkmark.
                            if file == workflow.propertiesSource {
                                // The checkmark marks the file currently shown.
                                Label(file.lastPathComponent, systemImage: "checkmark")
                            // Others plain.
                            } else {
                                // Other files are listed by name only.
                                Text(file.lastPathComponent)
                            }
                        }
                        // Tooltip with the full path.
                        .help(file.path)
                    }
                }
                // Shrink-wraps the control to its natural size instead of stretching.
                .fixedSize()
                // Nothing to switch to.
                .disabled(workflow.knownFiles.isEmpty)
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // Find in report; needs a loaded report.
                Button("Find", action: findInReport).disabled(!workflow.hasPropertiesReport)
                // Saves the report to a file; needs a loaded report.
                Button("Save Report…", action: workflow.saveReport).disabled(!workflow.hasPropertiesReport)
                // Copies the report text to the clipboard.
                Button("Copy Report") {
                    // Clears the pasteboard first (required before writing new data).
                    NSPasteboard.general.clearContents()
                    // Puts the report text on it as plain string.
                    NSPasteboard.general.setString(propertiesText, forType: .string)
                }
                // Needs a loaded report.
                .disabled(!workflow.hasPropertiesReport)
            }
            // Row is locked while a first read is in progress.
            .disabled(workflow.readingProperties && workflow.propertiesModel == nil)
            // Level, mode (grouped or raw), search, source columns, sidebar and long-line wrapping controls.
            PropertiesControls(level: $workflow.propertiesLevel, mode: $workflow.propertiesMode, search: $workflow.propertiesSearch,
                               // More two-way bindings.
                               show: $workflow.propertiesShow, showSources: $workflow.propertiesShowSources,
                               sidebarShown: $workflow.propertiesSidebarShown,
                               // Long-line choice is stored in AppStorage as raw text; this Binding converts to and from it.
                               longLines: Binding(get: { PropertiesLongLines.value(of: longLines) }, set: { longLines = $0.rawValue }),
                               // Count of search matches in the report, or nil when no report is loaded.
                               matches: workflow.propertiesModel.map { $0.matchCount(level: workflow.propertiesLevel, search: workflow.propertiesSearch, show: workflow.propertiesShow) })
            // Row: whole-file measurements to run.
            HStack {
                // Label.
                Text("Measure whole file:")
                // Bit rate, timing and Dolby settings scan.
                Toggle("Bit rates, timing and Dolby settings", isOn: $workflow.analysisChoices.scan)
                // Loudness and peaks measurement.
                Toggle("Loudness and peaks", isOn: $workflow.analysisChoices.loudness)
                    // Tooltip: it decodes audio so it is slower.
                    .help("Decodes the audio, so it takes longer")
                // Picture check (decodes video).
                Toggle("Picture check", isOn: $workflow.analysisChoices.picture)
                    // Tooltip: slower.
                    .help("Decodes the video, so it takes longer")
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // While measuring, offer Stop.
                if workflow.analysing {
                    // Stops the analysis (by: true means the user asked).
                    Button("Stop") { workflow.stopAnalysis(by: true) }
                // Otherwise, with a file and at least one measurement ticked, offer to run it again.
                } else if let source = workflow.propertiesSource, !workflow.analysisChoices.stages.isEmpty {
                    // Re-runs the measurements even if results exist.
                    Button("Measure Again") { workflow.analyseProperties(source, again: true) }
                }
                // For a file with a video track: find the stretches in black bars and review them before anything is saved (#618).
                if let source = workflow.propertiesSource, workflow.propertiesModel?.sections.contains(where: { $0.kind == "video" }) == true {
                    // Opens the review sheet, which reads the video itself; never saves on its own (D-133).
                    Button("Find Black Bars…") { blackBarsOpening = BlackBarsInVideoOpening(source: source) }
                        // Not while a measurement or a read is running, which use the same file.
                        .disabled(workflow.analysing || workflow.readingProperties)
                        // Tooltip.
                        .help("Look for stretches of the video with black bars, such as a letterboxed intro, and review them before saving. The video is not changed.")
                }
            }
            // Show the toggles as checkboxes.
            .toggleStyle(.checkbox)
            // When no report is loaded yet but a file is chosen, show its name.
            if workflow.propertiesModel == nil, let source = workflow.propertiesSource {
                // File name.
                Text(source.lastPathComponent)
                    // Headline-size heading text.
                    .font(.headline)
                    // One line.
                    .lineLimit(1)
                    // Middle cut.
                    .truncationMode(.middle)
                    // Tooltip with path.
                    .help(source.path)
            }
            // While reading the file, show a spinner and progress text.
            if workflow.readingProperties {
                // Horizontal stack that lays its children out left to right.
                HStack {
                    // Small spinner.
                    ProgressView().controlSize(.small)
                    // Text with any progress detail.
                    Text(workflow.propertiesProgress.isEmpty ? "Reading file…" : "Reading file… \(workflow.propertiesProgress)")
                        // Grey text.
                        .foregroundStyle(.secondary)
                    // Elapsed time note.
                    ElapsedNote(what: "Reading")
                }
            // If reading ended with a message (such as an error), show it, selectable.
            } else if !workflow.propertiesStatus.isEmpty {
                // The message.
                Text(workflow.propertiesStatus).foregroundStyle(.secondary).textSelection(.enabled)
            // With no report and no message, show the drop hint.
            } else if workflow.propertiesModel == nil {
                // Hint.
                Text("Drop a media file here to see its properties.")
                    // Grey text.
                    .foregroundStyle(.secondary)
            }
            // While measuring: every stage with its state, and the time left.
            if workflow.analysing && !workflow.analysisProgress.isEmpty {
                AnalysisProgressRows(progress: workflow.analysisProgress)
            // Otherwise the measurement status, when present.
            } else if !workflow.analysisStatus.isEmpty {
                // Horizontal stack that lays its children out left to right.
                HStack {
                    // Spinner while measuring.
                    if workflow.analysing { ProgressView().controlSize(.small) }
                    // Status text, selectable.
                    Text(workflow.analysisStatus).foregroundStyle(.secondary).textSelection(.enabled)
                }
            }
            // Group lets one set of modifiers apply to either branch.
            Group {
                // Grouped mode with a loaded report: structured view.
                if let model = workflow.propertiesModel, workflow.propertiesMode == .grouped {
                    // Passes the model and the display choices.
                    PropertiesBody(model: model, level: workflow.propertiesLevel, search: workflow.propertiesSearch,
                                   // More display choices.
                                   show: workflow.propertiesShow, showSources: workflow.propertiesShowSources,
                                   // Shows progress text while measuring.
                                   sidebarShown: workflow.propertiesSidebarShown, progress: workflow.analysing ? workflow.analysisStatus : "",
                                   showBadges: showBadges)
                        // Contains the sub-elements for VoiceOver.
                        .accessibilityElement(children: .contain)
                        // Label.
                        .accessibilityLabel("File properties")
                } else {
                    // Otherwise the raw text view, wrapping lines when the long-line setting says so.
                    PropertiesTextView(text: propertiesText, wrap: PropertiesLongLines.value(of: longLines) == .wrap)
                        // Label.
                        .accessibilityLabel("Media report")
                }
            }
            // Fill all the room.
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // Tinted while a drag hovers.
            .background(workflow.dropTargeted ? Color.accentColor.opacity(0.12) : Color.clear)
        }
        // Adds blank space around this block so it does not touch the window edge.
        .padding(16)
        // The Black Bars in This Video sheet, shown while the opening is set; the sheet closes itself through the closure.
        .onChange(of: blackBarsOpening?.id) { workflow.blackBarsShowing = $0 != nil }
        .sheet(item: $blackBarsOpening) { opening in
            // Needs the helper script inside the app; without it the sheet says so in the Run Log's words.
            if let script = Bundle.main.url(forResource: "remux_helper", withExtension: "py") {
                BlackBarsInVideoSheet(source: opening.source, script: script) { blackBarsOpening = nil }
                    // Guide button.
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Properties").padding(6) }
            } else {
                // A build without the helper cannot look for bars.
                VStack(spacing: 12) {
                    Text("The helper program is missing from this copy of the app, so black bars cannot be looked for.")
                    Button("Done") { blackBarsOpening = nil }.keyboardShortcut(.defaultAction)
                }.padding(20)
            }
        }
    }

    // Handles Command-F in the Properties tab: in grouped mode posts a notification that focuses the search field (NotificationCenter is a broadcast; the field listens for propertiesFocusSearch); in raw mode opens the text view's find bar.
    /// Command-F: the grouped view's search field, or the text find bar of a raw view.
    private func findInReport() {
        // Grouped mode: send the focus notification.
        if workflow.propertiesMode == .grouped { NotificationCenter.default.post(name: .propertiesFocusSearch, object: nil) }
        // Raw mode: show the find bar.
        else { PropertiesTextView.find() }
    }

    // The text of the properties report as shown or copied.
    private var propertiesText: String { workflow.propertiesText }

    // NOTE: the attribute @ViewBuilder is followed by a doc comment before the declaration. Harmless to the compiler, but unusual placement.
    @ViewBuilder
    /// Shows the file picker or its loaded viewer inside the assigned tab.
    /// Metadata tab: shows the editor once a document is loaded, otherwise the file picker pane.
    private var metadataPane: some View {
        // If a metadata document is loaded...
        if let document = workflow.metadataDocument {
            // ...show the editor on it with its draft changes.
            MetadataEditor(workflow: workflow, document: document, draft: workflow.metadataDraft)
        } else {
            // Otherwise show the file picker.
            metadataFilePane
        }
    }

    // Metadata file picker tab; scrolls when the window is shorter than 380 points of content.
    private var metadataFilePane: some View {
        // Content inside the scroll wrapper.
        ScrollsWhenCramped(minimumHeight: 380) { metadataFileContent }
    }

    // Content of the metadata file picker: drop hint, chooser, status and log.
    private var metadataFileContent: some View {
        // Vertical stack.
        VStack(alignment: .leading, spacing: 12) {
            // Hint of the accepted types (editable: MKV, MP4, M4V, MOV; TS family read-only).
            Text("Drop one MKV, MP4, M4V or MOV file, or a television recording (TS, M2TS, MTS), here to view metadata. Only MKV, MP4, M4V and MOV files can be edited.")
                // Full width.
                .frame(maxWidth: .infinity, alignment: .leading)
                // Inner space.
                .padding(8)
                // Tint while a drag hovers.
                .background(workflow.dropTargeted ? Color.accentColor.opacity(0.15) : Color.clear)
                // Rounded corners.
                .clipShape(RoundedRectangle(cornerRadius: 6))
                // Allow wrapping.
                .fixedSize(horizontal: false, vertical: true)
            // Row: chooser and chosen file.
            HStack(alignment: .top, spacing: 12) {
                // Opens the chooser.
                Button("Choose File…", action: workflow.chooseMetadataSource)
                    // Not while another task is busy.
                    .disabled(workflow.metadataLocked || workflow.inspecting || workflow.joining)
                // Queue the look-up and tag of several files at once (D-401).
                LookUpSeveralButton(workflow: workflow)
                // If a file is chosen...
                if let source = workflow.metadataSource {
                    // ...show its name and folder.
                    VStack(alignment: .leading, spacing: 4) {
                        // Name.
                        Text(source.lastPathComponent).fontWeight(.medium)
                        // Folder path.
                        Text(source.deletingLastPathComponent().path)
                            // Small text.
                            .font(.caption)
                            // Grey text.
                            .foregroundStyle(.secondary)
                    }
                    // Lets the user select and copy the text.
                    .textSelection(.enabled)
                }
                // Flexible empty space that pushes later items to the far edge.
                Spacer()
                // Offer a retry once a file is chosen and nothing is running.
                if workflow.metadataSource != nil && !workflow.metadataLocked {
                    // Reads the metadata again.
                    Button("Retry Metadata") { workflow.viewMetadata() }
                        // Not while busy.
                        .disabled(workflow.inspecting || workflow.joining)
                }
            }
            // Show a status area when there is a message.
            if !workflow.metadataStatus.isEmpty {
                // Show a progress bar while metadata work runs.
                if workflow.running && !workflow.queueRunning && workflow.tab == .metadata {
                    // Fraction from the estimator, or 0.
                    JobProgressView(title: "Metadata progress", fraction: workflow.estimator?.fraction ?? 0,
                                    estimator: workflow.estimator)
                }
                // The status message.
                Text(workflow.metadataStatus).font(.caption)
            }
            // Thin dividing line between sections.
            Divider()
            // Log pane.
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                // At least 130 points tall.
                .frame(minHeight: 130)
        }
        // Adds blank space around this block so it does not touch the window edge.
        .padding(16)
    }

    /// Align a live metric with its label and keep changing digits stable.
    /// Small label-over-value block for one live metric. Parameters: label is the caption, value is the text (monospaced digits so changing numbers do not jitter). Returns the stacked view.
    private func stat(_ label: String, _ value: String) -> some View {
        // Vertical stack that lays its children out top to bottom.
        VStack(alignment: .leading, spacing: 4) {
            // Label.
            Text(label).font(.caption).foregroundStyle(.secondary)
            // Value.
            Text(value).monospacedDigit()
        }
        // Fill width, left aligned.
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Format elapsed or media time consistently for queue statistics.
    /// Formats whole seconds as hours:minutes:seconds. Parameter seconds: the count. Returns text such as 1:02:03 using Duration formatting.
    private func formatJobTime(_ seconds: Int) -> String {
        // Duration.seconds wraps the count; .time(pattern:) formats it.
        Duration.seconds(seconds).formatted(.time(pattern: .hourMinuteSecond))
    }

    /// Keeps waiting jobs above a separate view of the active job’s statistics.
    /// Queue tab: waiting jobs on top and the current job statistics below, split by a draggable divider (VSplitView).
    private var queuePane: some View {
        // Vertical split view.
        VSplitView {
            // Top part stack.
            VStack(alignment: .leading, spacing: 8) {
                // Row of buttons.
                HStack {
                    // Add files.
                    Button("Add Files…", action: workflow.addFiles)
                        // Not while inspecting.
                        .disabled(workflow.inspecting)
                    // Queue all ready files.
                    Button("Queue Ready Files", action: workflow.addToQueue)
                        // Needs something runnable.
                        .disabled(workflow.inspecting || workflow.runnable.isEmpty)
                    // Flexible empty space that pushes later items to the far edge.
                    Spacer()
                    // Stop only when there is an active job.
                    if workflow.activeJob != nil { stopButton }
                    // Per-run choice of the after-queue action.
                    Picker("When finished", selection: $workflow.finishOverride) {
                // First entry: use the Settings choice (tag nil).
                Text("Use setting (\(CompletionAvailability.label(CompletionChoice.setting(in: UserDefaults.standard), automation.status)))").tag(CompletionChoice?.none)
                // One entry per completion choice.
                ForEach(CompletionChoice.allCases) { choice in
                    // Label and tag.
                    Text(CompletionAvailability.label(choice, automation.status)).tag(CompletionChoice?.some(choice))
                        // Greyed unless already selected.
                        .disabled(!CompletionAvailability.isAvailable(choice, automation.status) && workflow.finishOverride != choice)
                }
            }
            // Shrink-wraps the control to its natural size instead of stretching.
            .fixedSize()
            // Tooltip shown when the pointer rests on the control.
            .help("What the Mac does when every queued job has finished, for this run only. Settings, General, sets the usual choice.")
            // VoiceOver hint when permission was denied.
            .accessibilityHint(automation.status == .denied ? "Sleep, Restart and Shut down are not available. " + CompletionAvailability.help : "")
            // Refresh permission when shown.
            .onAppear { automation.refresh() }
            // Only when denied...
            if automation.status == .denied {
                // ...button to open System Settings.
                Button("Allow in System Settings…") {
                    // Opens the Automation page if the address is valid.
                    if let address = URL(string: AutomationStatus.settingsAddress) { NSWorkspace.shared.open(address) }
                }
                // Tooltip shown when the pointer rests on the control.
                .help("Sleep, Restart and Shut down are not available: macOS has not allowed MeedyaMuxer to control System Events. " + CompletionAvailability.help)
                // Spoken name for VoiceOver users, because the visible label is not enough.
                .accessibilityLabel("Open Automation settings. Sleep, Restart and Shut down are not available until you allow it.")
            }
            // Starts the queue.
            primaryWorkflowButton(Button("Run Queue", action: workflow.runQueue))
                        // Needs pending jobs and an idle app.
                        .disabled(workflow.pendingJobs.isEmpty || workflow.running || workflow.inspecting)
                }
                // Adds blank space left and right of this block.
                .padding(.horizontal, 16)
                // Top margin.
                .padding(.top, 10)
                // When no files...
                if workflow.sources.isEmpty {
                    // ...hint.
                    Text("Drop files here or click Add Files.").foregroundStyle(.secondary)
                        // Caption-size text, smaller than body text.
                        .font(.caption)
                        // Adds blank space around this block so it does not touch the window edge.
                        .padding(.horizontal, 16)
                // Otherwise...
                } else {
                    // ...counts of inputs and ready inputs.
                    Text("\(workflow.sources.count) \(workflow.sources.count == 1 ? "input" : "inputs") · \(workflow.runnable.count) ready. Queue uses the settings in Remuxing.")
                        // Grey text.
                        .foregroundStyle(.secondary)
                        // Caption-size text, smaller than body text.
                        .font(.caption)
                        // Adds blank space around this block so it does not touch the window edge.
                        .padding(.horizontal, 16)
                    // If some inputs are not ready and inspection has finished...
                    if workflow.runnable.count != workflow.sources.count && !workflow.inspecting {
                        // ...link to the Remuxing tab to review them.
                        Button("Review Inputs in Remuxing") { workflow.tab = .remuxing }
                            // Link style.
                            .buttonStyle(.link)
                            // Adds blank space around this block so it does not touch the window edge.
                            .padding(.horizontal, 16)
                    }
                }
                // The same overall bar as the Remuxing tab, with which job of how many is running (#404).
                if workflow.activeJob != nil || workflow.progressValue > 0 {
                    // Label and fraction, plus which job of how many (position).
                    QueueOverallProgressView(label: workflow.progressLabel, fraction: workflow.progressValue,
                                             position: workflow.queuePosition)
                        // Adds blank space around this block so it does not touch the window edge.
                        .padding(.horizontal, 16)
                }
                // Waiting jobs list (and the job being processed), full height.
                if !workflow.pendingJobs.isEmpty || workflow.activeJob != nil {
                    // Expanded list.
                    pendingQueue(expanded: true)
                } else {
                    // Otherwise a note.
                    Text("No jobs waiting.").foregroundStyle(.secondary).padding(.horizontal, 16)
                }
                // Finished jobs when there are any.
                if !workflow.finishedJobs.isEmpty { finishedJobsList }
                // Stopped jobs.
                if !workflow.stoppedReviews.isEmpty { stoppedJobs }
                // Held lookups.
                if !workflow.heldLookups.isEmpty { heldLookups }
                // Spacer with no minimum size pushes content up.
                Spacer(minLength: 0)
            }
            // At least 130 points tall.
            .frame(minHeight: 130, maxHeight: .infinity)
            // Tint while a drag hovers.
            .background(workflow.dropTargeted ? Color.accentColor.opacity(0.12) : Color.clear)
            // Bottom part scrolls.
            ScrollView {
                // Vertical stack that lays its children out top to bottom.
                VStack(alignment: .leading, spacing: 10) {
                    // Heading text.
                    Text("Current Job").font(.headline)
                    // When a job is active and has a start time...
                    if let job = workflow.activeJob, let started = workflow.jobStartedAt {
                        // ...row with a Running badge and the job name.
                        HStack {
                            // Badge.
                            JobStateBadge(state: .running)
                            // Name, selectable.
                            Text(job.name).fontWeight(.medium).textSelection(.enabled)
                        }
                        // Current phase text, or a starting message.
                        Text(workflow.jobStatistics?.phase ?? "Starting…")
                            // Grey text.
                            .foregroundStyle(.secondary)
                        // Progress view for the current job.
                        JobProgressView(title: "Current job progress", fraction: workflow.jobFraction,
                                        // Estimator and phase.
                                        estimator: workflow.estimator, phase: workflow.jobStatistics?.phase,
                                        // Bytes for the queue.
                                        queue: workflow.queueBytes)
                        // Latest worker statistics (speed, media time, bytes), or nil.
                        let metrics = workflow.jobStatistics
                        // TimelineView re-draws once per second so elapsed time keeps ticking even if no new statistics arrive.
                        TimelineView(.periodic(from: .now, by: 1)) { _ in
                            // Row of stats.
                            HStack(alignment: .top, spacing: 12) {
                                // Percent done.
                                stat("Progress", workflow.jobFraction.formatted(.percent.precision(.fractionLength(0))))
                                // Elapsed time: started.duration(to: .now) is a Duration; .components.seconds gives whole seconds.
                                stat("Elapsed", formatJobTime(Int(started.duration(to: .now).components.seconds)))
                                // Speed multiple (ffmpeg's speed= value), shown only when finite and above zero, else a dash; flatMap turns the optional into formatted text.
                                stat("Processing speed", metrics?.speed.flatMap { speed in
                                    speed.isFinite && speed > 0 ? speed.formatted(.number.precision(.fractionLength(0...2))) + "×" : nil
                                } ?? "—")
                                // Tooltip: speed relative to playback time.
                                .help("FFmpeg processing speed relative to playback time")
                                // Media time the encoder has processed so far (non-negative), else dash.
                                stat("Video time done", metrics?.mediaSeconds.flatMap { $0 >= 0 ? formatJobTime($0) : nil } ?? "—")
                                // Bytes written so far, formatted as file size, else dash.
                                stat("Written so far", metrics?.outputBytes.flatMap {
                                    $0 >= 0 ? ByteCountFormatter.string(fromByteCount: $0, countStyle: .file) : nil
                                } ?? "—")
                            }
                        }
                    // No active job...
                    } else {
                        // ...show the last result, or that no remux job runs.
                        Text(workflow.queueResult.isEmpty ? "No remux job is running." : workflow.queueResult)
                            // Grey text.
                            .foregroundStyle(.secondary)
                    }
                }
                // Adds blank space around this block so it does not touch the window edge.
                .padding(16)
                // Left aligned full width.
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // At least 160 points tall.
            .frame(minHeight: 160)
        }
    }

    // The app's scenes: main window, Guide window and Settings window.
    var body: some Scene {
        // Main window; id lets the app open it by name.
        Window(InstanceSlots.windowTitle(appTitle, number: ThisCopy.number), id: "main") {
            // Column layout with no spacing.
            VStack(spacing: 0) {
                // Banner offering to install the app into Applications once the user is done.
                if workflow.pendingInstallOffer {
                    // Horizontal stack that lays its children out left to right.
                    HStack(spacing: 10) {
                        // Message.
                        Text("MeedyaMuxer can install itself into Applications › MeedyaSuite when you have finished.")
                            // Callout size.
                            .font(.callout)
                            // Allow wrapping.
                            .fixedSize(horizontal: false, vertical: true)
                        // Flexible empty space that pushes later items to the far edge.
                        Spacer()
                        // Runs the install-move offer; asked: true means the user clicked.
                        Button("Install…") { InstallAlerts.offerMove(asked: true) }
                        // Hides the banner for now.
                        Button("Not Now") { workflow.pendingInstallOffer = false }
                    }
                    // Adds blank space around this block so it does not touch the window edge.
                    .padding(.horizontal, 16)
                    // Adds blank space around this block so it does not touch the window edge.
                    .padding(.vertical, 6)
                    // Faint grey background.
                    .background(Color.secondary.opacity(0.12))
                }
                // Tab selector bound to the workflow tab.
                Picker("Workflow", selection: $workflow.tab) {
                    // Tab Remuxing.
                    Text("Remuxing").tag(WorkflowTab.remuxing)
                    // Tab Joining.
                    Text("Joining").tag(WorkflowTab.joining)
                    // A count of waiting jobs on the tab itself, so the Queue tab shows there is work in it (#387).
                    // Queue tab text includes the waiting count when there are jobs.
                    Text(workflow.pendingJobs.isEmpty ? "Queue" : "Queue (\(workflow.pendingJobs.count))").tag(WorkflowTab.queue)
                    // Tab Properties.
                    Text("Properties").tag(WorkflowTab.properties)
                    // Tab Metadata.
                    Text("Metadata").tag(WorkflowTab.metadata)
                }
                // Draw the picker as a segmented control (a row of joined buttons).
                .pickerStyle(.segmented)
                // No visible label.
                .labelsHidden()
                // Max width.
                .frame(maxWidth: 560)
                // Adds blank space around this block so it does not touch the window edge.
                .padding(.vertical, 8)
                // Adds blank space around this block so it does not touch the window edge.
                .padding(.horizontal, 36)
                // Centre within the window width.
                .frame(maxWidth: .infinity)
                // Guide button on the right edge, opening the page for the selected tab.
                .overlay(alignment: .trailing) {
                    // The topic is the tab's name capitalised; padding keeps it off the edge.
                    GuideButton(topic: workflow.tab.rawValue.capitalized).padding(.trailing, 12)
                }
                // Thin dividing line between sections.
                Divider()
                // Show the pane for the chosen tab.
                switch workflow.tab {
                // Joining.
                case .joining:
                    // Joining pane.
                    joiningPane
                // Metadata.
                case .metadata:
                    // Metadata pane.
                    metadataPane
                // Queue.
                case .queue:
                    // Queue pane.
                    queuePane
                // Properties.
                case .properties:
                    // Properties pane.
                    propertiesPane
                // Remuxing.
                case .remuxing:
                    // Toolbar above the list.
                    queueToolbar
                        // Adds blank space around this block so it does not touch the window edge.
                        .padding(.horizontal, 16)
                        // Adds blank space around this block so it does not touch the window edge.
                        .padding(.vertical, 10)
                    // The three-part column.
                    queueColumn
                }
                // Thin dividing line between sections.
                Divider()
                // Version text at the foot.
                Text(appVersion)
                    // Small monospaced-digit text.
                    .font(.caption.monospacedDigit())
                    // Grey text.
                    .foregroundStyle(.secondary)
                    // Selectable for copying into bug reports.
                    .textSelection(.enabled)
                    // Tooltip: build time in UTC, or a fallback message.
                    .help(appBuildTime.map { "Built \($0) (UTC)" } ?? "Build time not recorded")
                    // Right aligned.
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    // Adds blank space around this block so it does not touch the window edge.
                    .padding(.horizontal, 12)
                    // Adds blank space around this block so it does not touch the window edge.
                    .padding(.vertical, 5)
            }
            // Minimum window size.
            .frame(minWidth: 580, minHeight: 600, alignment: .topLeading)
            // Accepts dropped files (file URLs); dropTargeted tracks the hover and dropFiles handles the drop.
            .onDrop(of: [.fileURL], isTargeted: $workflow.dropTargeted, perform: workflow.dropFiles)
            // The unsure-lookup question (D-305). Shown only while no other sheet or question holds the window; the question
            // itself lives in the workflow, so closing and reopening the window shows it again.
            .sheet(item: Binding<CatalogSheetItem?>(get: { workflow.catalogSheetVisible ? CatalogSheetItem() : nil },
                                                    set: { _ in })) { _ in
                // The open question, if it ended meanwhile the sheet is empty for the moment it takes to close.
                if let question = workflow.catalogAsk.question {
                    CatalogQuestionSheet(question: question, phase: workflow.catalogAsk.phase,
                                         foundFromLink: workflow.catalogAsk.foundFromLink, canStop: workflow.canStop,
                                         answer: { workflow.answerCatalogQuestion($0) }, stop: { workflow.stopJob() })
                        // A new question starts with its own selection and text.
                        .id(question.id)
                }
            }
            // Chapter editor sheet shown when chapterTarget is set.
            .sheet(item: $workflow.chapterTarget) { target in
                // Editor; its closure receives the finished edit.
                ChapterEditorView(target: target) { workflow.finishChapters(target, $0) }
                    // Guide button.
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Chapter editor").padding(6) }
            }
            // The Save from a Disc sheet, shown while the opening is set; it closes itself through the closure (D-484). It belongs to the
            // main window, beside the chapter sheet, so Open Disc works on every tab (it did nothing unless Properties was selected).
            .sheet(item: $workflow.discOpening) { opening in
                if let script = Bundle.main.url(forResource: "remux_helper", withExtension: "py") {
                    DiscSheet(opening: opening, script: script, host: workflow.discHost) { workflow.discOpening = nil }
                        // Guide button.
                        .overlay(alignment: .topTrailing) { GuideButton(topic: "Discs").padding(6) }
                } else {
                    // A build without the helper cannot read a disc.
                    VStack(spacing: 12) {
                        Text("The helper program is missing from this copy of the app, so discs cannot be read.")
                        Button("Done") { workflow.discOpening = nil }.keyboardShortcut(.defaultAction)
                    }.padding(20)
                }
            }
            // Per-file options sheet shown when editor is set.
            .sheet(item: $workflow.editor) { selection in
                // Only if the file has been inspected.
                if let inspection = workflow.inspections[selection.source] {
                    // Editor view for this file.
                    QueueFileEditor(source: selection.source, inspection: inspection,
                                    // trimmed: whether a trim is set.
                                    trimmed: workflow.trimRange(selection.source) != nil,
                                    // Draft options are edited in place.
                                    options: $workflow.draft,
                                    // apply: stores the result as this file's override.
                                    apply: { workflow.overrides[selection.source] = $0 },
                                    // Starting custom name.
                                    initialName: workflow.customNames[selection.source],
                                    // preview: computes the output name for given options and typed name.
                                    preview: { workflow.previewOutput(selection.source, options: $0, typed: $1) },
                                    // saveName: stores the typed name.
                                    saveName: { workflow.customNames[selection.source] = $0 })
                    // Guide button.
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Remuxing").padding(6) }
                }
            }
        }
        // Default window size.
        .defaultSize(width: 760, height: 620)
        // App-wide menu commands.
        .commands {
            // Main app menu commands.
            AppCommands(workflow: workflow, allowsMoreCopies: allowMoreCopies)
            // Chapter menu commands.
            ChapterCommands()
        }
        // Guide window with its own id.
        Window("MeedyaMuxer Guide", id: GuideSelection.window) { GuideView() }
            // Default size.
            .defaultSize(width: 820, height: 600)
        // Settings window (Command-comma).
        Settings {
            // One fixed frame for every section, so changing section never resizes the window (D-180).
            // Settings shell builds each section's page from this closure.
            SettingsShell(page: { section in
                // Only one copy at a time may change settings (D-326).
                SettingsGate(lock: ThisCopy.settingsLock) {
                // Choose by section.
                switch section {
                // General.
                case .general: GeneralSettings()
                // Remuxing.
                case .remuxing: RemuxSettings()
                // Output names.
                case .outputNames: OutputNameSettings()
                // Joining.
                case .joining: JoiningSettings()
                // Track titles.
                case .trackTitles: TrackTitleSettings()
                // Chapters.
                case .chapters: ChapterSettings()
                // Pictures.
                case .pictures: PictureLimitSettings()
                // Subtitles.
                case .subtitles: SubtitleSettings()
                // Audio.
                case .audio: AudioSettings()
                // Catalogs.
                case .catalogs: CatalogSettings()
                // Credits.
                case .credits: CatalogCredits()
                }
                }
            // Footer guide button.
            }, footer: { GuideButton(topic: "Settings") })
        }
        // The window takes its size from the shell's frame, not from the section shown, and the user can resize it.
        // Min size from content, resizable.
        .windowResizability(.contentMinSize)
    }
}


/// Keeps a pairing popup's hover text equal to its chosen track title, so a title the popup had to cut is still readable.
private final class PairingTooltipKeeper: NSObject {
    /// The popup being watched (weak: the dialog owns it).
    private weak var button: NSPopUpButton?

    /// Starts watching a popup and sets its tooltip from the current choice.
    init(_ button: NSPopUpButton) {
        // Remember the popup.
        self.button = button
        // NSObject's own setup.
        super.init()
        // Tell this object whenever the choice changes.
        button.target = self
        // The method called on a change.
        button.action = #selector(choiceChanged)
        // Set the first tooltip.
        choiceChanged()
    }

    /// Copies the chosen title into the tooltip.
    @objc private func choiceChanged() {
        // The chosen title, or nothing when the popup is empty.
        button?.toolTip = button?.titleOfSelectedItem
    }
}
