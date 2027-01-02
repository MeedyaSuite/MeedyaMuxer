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
enum TrackTitleDefaults {
    // UserDefaults key: rename video tracks (resolution and HDR format titles).
    static let video = OptionDefaults.renameVideoKey
    // UserDefaults key: rename main audio tracks (language, codec, channel layout).
    static let audio = OptionDefaults.renameAudioKey
    // UserDefaults key: rename subtitle and caption tracks (language and role, including SDH).
    static let subtitle = OptionDefaults.renameSubtitlesKey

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
enum SubtitleDefaults {
    // Key: keep subtitles and captions in new batches.
    static let keep = OptionDefaults.keepSubtitlesKey
    // Key: also create CEA-608 closed captions (the older analogue-era caption format) when the output supports them.
    static let cea608 = OptionDefaults.cea608Key
    // Key: also create CEA-708 closed captions (the digital successor to CEA-608) when the output supports them.
    static let cea708 = OptionDefaults.cea708Key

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
    @AppStorage(Self.protectUncheckedKey) var protectUnchecked = true
    // What to do when a speaker layout does not fit ALAC (Apple Lossless); see SpeakerFallback.
    @AppStorage(SpeakerFallback.key) private var speakerFallback = SpeakerFallback.standard
    // Which versions of a Dolby TrueHD track get lossless copies (#812); see TrueHDVersions.
    @AppStorage(TrueHDVersions.key) private var truehdVersions = TrueHDVersions.standard
    // What to do with uncompressed sound of 24 bits or more (D-603); see DeepPCMChoice.
    @AppStorage(DeepPCMChoice.key) private var deepPCM = DeepPCMChoice.standard
    // How surround sound is folded into fewer speakers (#793, D-630); see DownmixStyle.
    @AppStorage(DownmixStyle.key) private var downmixStyle = DownmixStyle.standard
    // Whether jobs count on space macOS can clear (D-633); see ClearableSpace.
    @AppStorage(ClearableSpace.key) private var usesClearableSpace = true
    @AppStorage(ClearableSpace.clearFirstKey) private var clearsSpaceFirst = false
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
            SettingNote(summary: "The app uses the other encoder if your preferred encoder is unavailable. FFmpeg's own built-in AAC encoder is the last resort, used only when neither is available or Apple's fails while encoding, and for quad, 4.0, 6.0, hexagonal, 6.1 and octagonal speaker layouts, where Apple's encoder loses speakers.")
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
            // Which versions inside a Dolby TrueHD track get lossless copies (#812, D-644).
            Picker(TrueHDVersions.title, selection: Binding(
                get: { truehdVersions.hasPrefix("choose:") ? "choose" : truehdVersions == TrueHDVersions.ask ? TrueHDVersions.ask : TrueHDVersions.standard },
                set: { truehdVersions = $0 == "choose" ? TrueHDVersions.stored(TrueHDVersions.names) : $0 })) {
                Text("Fullest version only (Recommended)").tag(TrueHDVersions.standard)
                Text("Versions I choose").tag("choose")
                Text("Ask for each file").tag(TrueHDVersions.ask)
            }
            if truehdVersions.hasPrefix("choose:") {
                ForEach(TrueHDVersions.names, id: \.self) { name in
                    Toggle(TrueHDVersions.words(name), isOn: Binding(
                        get: { TrueHDVersions.list(truehdVersions).contains(name) },
                        set: { truehdVersions = TrueHDVersions.stored(TrueHDVersions.toggled(TrueHDVersions.list(truehdVersions), name, on: $0)) }))
                }
            }
            SettingNote(summary: "Some Dolby and DTS tracks hold their own 5.1 or stereo beside the full sound. Each file can override this in Edit Options.",
                        detail: "A Dolby TrueHD track can hold its own 5.1 and stereo beside the 7.1, and a DTS-HD Master Audio 7.1 "
                        + "track its own 5.1: these are copied when a lossless copy is switched on. A Dolby Digital Plus 7.1 track holds a "
                        + "5.1 that has already lost some detail, so ticking 5.1 copies it unchanged as Dolby Digital, with or without a "
                        + "lossless copy. Each copy is checked against its own version, and a track only offers the versions it really "
                        + "has. Dolby Atmos and DTS:X objects cannot be copied, so keep the original track for those.")
            // Whether jobs count on space macOS can clear (D-633).
            Picker(ClearableSpace.title, selection: $usesClearableSpace) {
                Text("Also use space macOS can clear (Recommended)").tag(true)
                Text("Only use space that is free now").tag(false)
            }
            SettingNote(summary: "macOS can clear space when a drive is nearly full, which is why Finder shows more than is free.",
                        detail: "macOS can clear old local backup snapshots, caches, and this Mac's copies of files that are also in iCloud "
                        + "(they download again when opened). It does so only when the drive is nearly full, and not at once, so 15 GB "
                        + "is kept back and a job may pause while space is cleared. If not enough is cleared in time, the job stops "
                        + "and your files are unchanged.")
            Toggle(ClearableSpace.clearFirstTitle, isOn: $clearsSpaceFirst)
                .disabled(!usesClearableSpace)
            SettingNote(summary: "For a job that needs more than is free now, ask macOS for the space before starting.",
                        detail: "The app briefly reserves space so the drive looks nearly full, and macOS then clears old local backup "
                        + "snapshots, caches and this Mac's copies of iCloud files, possibly far more than the job needs. Cleared iCloud "
                        + "files download again when opened. It can take some minutes, and other apps may see a nearly full drive while "
                        + "it runs. macOS decides what it clears, so it may not be enough.")
            // How surround sound is folded into fewer speakers (#793, D-630).
            Picker("When surround sound is folded into fewer speakers", selection: Binding(
                get: { DownmixStyle.all.contains(downmixStyle) ? downmixStyle : DownmixStyle.standard },
                set: { downmixStyle = $0 })) {
                ForEach(DownmixStyle.all, id: \.self) { Text(DownmixStyle.title($0)).tag($0) }
            }
            SettingNote(summary: "The surround is hidden inside the remaining speakers, so a surround receiver can bring it out again.",
                        detail: "The surround is hidden inside the remaining speakers, so a surround receiver can bring it out again. On ordinary "
                        + "speakers it plays as normal sound, slightly quieter than a plain mix. Made with FFmpeg, not a Dolby encoder. The extra "
                        + "Dolby Pro Logic II stereo copy always uses the surround mix. Each file can override this in Edit Options.")
            // What a new file does with uncompressed sound of 24 bits or more (D-603). The Binding guards against a stored value that is no longer offered.
            Picker("Large uncompressed sound (24-bit and above)", selection: Binding(
                // Read: show the stored choice only if it is still a known option, otherwise show the standard one.
                get: { DeepPCMChoice.all.contains(deepPCM) ? deepPCM : DeepPCMChoice.standard },
                // Write: store whatever the user picked.
                set: { deepPCM = $0 })) {
                // One menu entry per known choice, titled by DeepPCMChoice.title.
                ForEach(DeepPCMChoice.all, id: \.self) { Text(DeepPCMChoice.title($0)).tag($0) }
            }
            // Says the rule, what it never changes, and where each file can override it.
            SettingNote(summary: "24-bit, 32-bit and float PCM is stored as ALAC (MP4, MOV) or FLAC (MKV).",
                        detail: "Uncompressed sound (PCM) of 24 bits or more makes very large files. ALAC (Apple's lossless format) and FLAC hold "
                        + "exactly the same sound in less space, and the app compares the decoded sound with the original before saving. 32-bit and float "
                        + "sound is stored at 24 bits, and the Run Log says \"rounded to 24 bits\" when that changes anything. 16-bit PCM is not changed. "
                        + "A track whose speakers neither format can name, or whose sound would be damaged, stays uncompressed, and the Run Log says why. "
                        + "Choose Keep uncompressed if you edit the file in software that needs PCM. Each file can override this in Edit Options.")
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
                        + "could not be checked for it is only copied untouched or turned into 24-bit lossless sound. "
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
    // Whether every Run Log line starts with the time (D-561); off by default.
    @AppStorage(RunLogDockRules.timesKey) private var runLogTimes = false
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
            // The time at the start of every Run Log line (D-561): off by default.
            Toggle("Show the time at the start of every Run Log line", isOn: $runLogTimes)
                .help("Puts the clock time before each line of the Run Log in the window. The saved log files always have the time. Off by default.")
            SettingNote(summary: "Off by default. The saved log files always have the time of every line.")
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
struct RemuxSettings: View {
    // Key: move the source file to the Trash after a verified export; off by default.
    static let trashSourceKey = OptionDefaults.trashSourceKey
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
    // Replace-same-format-sources default off (D-519): an original is never replaced unless the person opts in here or for one file.
    @AppStorage(OptionDefaults.replaceSameFormatKey) private var replaceSameFormat = false
    // Which picture shape an MKV declares when a recording switches between 4:3 and 16:9; "longest" is the default.
    @AppStorage(PictureShapeChoice.key) private var pictureShape = "longest"
    // Data sidecar default on: nothing is silently dropped.
    @AppStorage(Self.dataSidecarKey) private var dataSidecar = true
    // Whether a warning about only-cosmetic losses asks every time or just continues and lists them in the Run Log.
    @AppStorage(LossNotice.choiceKey) private var cosmeticChoice = LossNotice.askEveryTime
    // Where a batch-wide "Add Dolby Vision" reaches (D-362): the main video only unless switched.
    @AppStorage(HDRAddScope.key) private var hdrAddScope = HDRAddScope.main
    // Measure every scene when adding Dolby Vision to HDR10 (D-552); off unless turned on.
    @AppStorage(OptionDefaults.measureEveryKey) private var measureEveryScene = false
    // What a DVD's picture subtitles become in an MP4 (D-547): both unless changed. A file or a disc job can choose otherwise (D-518).
    @AppStorage(DVDSubtitleChoice.key) private var dvdSubtitles = DVDSubtitleChoice.standard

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
            Toggle(OptionText.trashSource.title, isOn: $trashSource)
            // Says it applies only after a verified export.
            SettingNote(summary: "Applies to new batches. The source goes to the Trash after a verified export.",
                        detail: "Applies to new batches. The app moves the source to Trash after it publishes a verified export. Same-format replacement has its own option.")
            // Replace-same-format-sources switch for new batches (D-519); a file's own Edit Options choice still wins (D-518).
            Toggle(OptionText.replaceSources.title, isOn: $replaceSameFormat)
            // Says when it applies and what it never touches.
            SettingNote(summary: "Off unless you turn it on. Applies to new batches; a file's own Edit Options choice wins.",
                        detail: "Off by default, so a copy in the same format gets a new name and your original stays where it is. "
                        + "When on, a same-format copy takes the original's name and the original goes to the Trash after a verified "
                        + "export. It applies to new batches; Edit Options for one file can still choose differently. Audio exports "
                        + "never replace or trash the original, whatever this says.")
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
            // Measure every scene for Dolby Vision from HDR10 (D-552); a file's own Edit Options choice wins (D-518).
            Toggle("Measure every scene for Dolby Vision from HDR10 (takes about 20 minutes for a 2-hour 4K film)", isOn: $measureEveryScene)
            // What it does and when it is used anyway.
            SettingNote(summary: "Off unless you turn it on. Without it, the quick route is used when the video carries its brightness figures.",
                        detail: "Off by default. Adding Dolby Vision to an HDR10 video normally uses the brightness figures stored in the file, which is quick. "
                        + "When on, the app measures the brightness of each scene instead, which takes about 20 minutes for a 2-hour 4K film and "
                        + "gives scene-by-scene data. A video with no brightness figures is always measured, and so is one that also gets HDR10+. "
                        + "The data is measured by MeedyaMuxer, not the film-maker's own. A file's own Edit Options choice wins.")
            // DVD picture subtitles in an MP4 (D-547); a Binding guards against an unknown stored value.
            HStack {
                Picker(DVDSubtitleChoice.label, selection: Binding(
                    // Read: only a known value is shown; anything else is the built-in default.
                    get: { DVDSubtitleChoice.all.contains(dvdSubtitles) ? dvdSubtitles : DVDSubtitleChoice.standard },
                    // Write: store the user's pick.
                    set: { dvdSubtitles = $0 })) {
                    ForEach(DVDSubtitleChoice.all, id: \.self) { Text(DVDSubtitleChoice.title($0)).tag($0) }
                }
                // The 'i' note with the technical name.
                OptionInfoButton(entry: OptionText.dvdSubtitles)
            }
            // What MOV and a failed text read do; a file's or a disc job's own choice wins.
            SettingNote(summary: DVDSubtitleChoice.summary + " A file's own Edit Options choice, or the choice on the disc sheet, wins.",
                        detail: OptionText.dvdSubtitles.note + " A file's own Edit Options choice, or the choice on the disc sheet, wins.")
            // Web-optimised switch (moov atom before the media data, the "fast start" layout).
            Toggle("Make MP4 and MOV files web-optimised", isOn: $webOptimised)
            // Explains the extra pass, the free space needed and that edits follow the setting.
            SettingNote(summary: "Puts the file's index at the front so a player reading it over a network can start at once.",
                        detail: "Puts the index of every new MP4, M4A and MOV file at the front, so a player reading it over a network "
                        + "can start at once. It takes one extra pass over the file and needs about the file's size in free "
                        + "space; without room, the file is saved as it is and the Run Log says why. Saving an edit of an "
                        + "existing file (chapters, Metadata, track titles) follows this setting too, even if that means "
                        + "rewriting the file once; with it off, edits keep the layout. MKV files need no such step. "
                        + "To repair files you already have, use Jobs, Fix Streaming Layout.")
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
                        + "Your original "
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
                        + "are saved, whatever this switch says. The words are also saved as separate text files beside the film. "
                        + "It is off by default because the check reads every picture subtitle track.")
            // Brighten the sing-along colours (D-447).
            Toggle("Brighten sing-along colours", isOn: $singAlongBrighten)
            // Plain caption.
            SettingNote(summary: "Makes the sing-along text brighter without changing its colours.",
                        detail: "The colours on the disc are dim. On (the default) raises their brightness, keeping each colour's hue and keeping "
                        + "the three (not yet sung, being sung, sung) clearly different from each other over bright video. Off writes the exact "
                        + "disc colours. Either way the original picture "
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
            .help("Chooses which answer is already selected under Sound formats in the review window. You are still asked every time.")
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
                .help("When a file with chapters becomes an MP4, M4V or MOV, each chapter without a picture gets the first clear picture without text near its start. Pictures already there are kept. About 0.3 MB each.")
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
            SettingNote(summary: "Chapter pictures are kept in MP4, M4V, M4A, M4B, MOV and MP3 files.",
                        detail: "Chapter pictures are kept in MP4, M4V, M4A, M4B, MOV and MP3 files. MKV, WebM, FLAC and Ogg cannot hold them, and the app lists each picture it leaves out before saving.")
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
    /// Which versions of a Dolby TrueHD track get lossless copies: "fullest", "5.1", "stereo" (#812). A worker without this field copies the fullest.
    let truehd_versions: [String]
    /// What to do with uncompressed sound of 24 bits or more: "compress" (ALAC or FLAC) or "keep" (D-603). A worker without this field uses "compress".
    let deep_pcm: String
    /// How surround sound is folded into fewer speakers: "surround" (hidden in the mix) or "plain" (#793, D-630).
    let downmix_style: String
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
    /// What a DVD's picture subtitles become in an MP4: "both", "text" or "keep" (D-547), fixed when the job is queued (override, then Settings,
    /// then the built-in default; D-518). A worker without the key treats a missing value as "both".
    let dvdSubtitlesMP4: String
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
struct RemuxTrimTarget: Identifiable {
    // The clip the trim player is open on.
    let clip: JoinClip
    // Identifiable conformance: SwiftUI sheets need a stable id, taken from the clip.
    var id: UUID { clip.id }
}

/// Identifies the video stream and the exact HDR operations planned for it.
struct HDRStreamJob: Encodable {
    // Index of the video stream in the file.
    let stream: Int
    // Which source to build Dolby Vision from ("hdr10plus", "hdr10", "hlg" or "measured", worker names); nil for none.
    let generate_dolby_vision: String?
    // Remove Dolby Vision layers from this stream.
    let strip_dolby_vision: Bool
    // Remove HDR10+ dynamic metadata from this stream.
    let strip_hdr10plus: Bool
    // Change this stream's Dolby Vision 7 to 8.1 (#582, D-429).
    let convert_dolby_vision_81: Bool
    // The person approved, for this file, losing a full second layer (FEL). Only true when the loss row was shown and agreed.
    let accept_fel_loss: Bool
    // Add HDR10+ made by measuring the picture, keeping any Dolby Vision (D-552). Written only when the worker offers it.
    let add_hdr10plus: Bool
}

// HDRChoices (the editable HDR selections) now lives in OptionApplicability.swift with the rule that resolves them (D-362).

/// Names the retained picture when the inspected tracks agree on the result: HDR10 base, HLG base, SDR base or HDR10+ (D-549).
func dolbyVisionRemovalLabel(for videos: [VideoHDRInspection], alsoRemovingHDR10Plus: Bool) -> String {
    // Streams where Dolby Vision removal is allowed.
    let eligible = videos.filter { $0.eligible.contains("strip-dv") }
    // Nothing eligible: plain label.
    guard !eligible.isEmpty else { return "Remove Dolby Vision" }
    // The picture each eligible stream would keep, from its own Dolby Vision record.
    var shown = HDRShown()
    for video in eligible { shown.removeBases.formUnion(HDRShown.of(video.facts).removeBases) }
    // Every eligible stream keeps HDR10+ unless the person removes it too.
    let keepsPlus = !alsoRemovingHDR10Plus && eligible.allSatisfy { $0.eligible.contains("strip-hdr10plus") }
    return shown.removeLabel(keepsHDR10Plus: keepsPlus)
}

/// File types and output formats.
enum MediaTypes {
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

/// Lists the eligible lossless donors for one language and audio role.
struct ALACSourceGroup: Decodable, Identifiable {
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


/// The box shown in the Joining tab when a join is refused (D-539): an icon, the heading, the plain reason and the buttons that fit.
/// What each button does is the workflow's (`useMKVForJoin`, `showJoinRefusalDetails`, `chooseFolderAfterRefusal`, `dismissJoinRefusal`).
private struct JoinRefusalBoxView: View {
    // What the box says and offers.
    let box: JoinRefusalBox
    // The workflow the buttons act on.
    let workflow: Workflow

    /// Runs the action of one button.
    private func press(_ button: JoinRefusalButton) {
        switch button {
        case .useMKV: workflow.useMKVForJoin()
        case .showDetails: workflow.showJoinRefusalDetails()
        case .chooseFolder: workflow.chooseFolderAfterRefusal()
        case .close: workflow.dismissJoinRefusal()
        case .useWholeClip(let clip): workflow.useWholeClipForJoin(clip: clip)
        case .removeClip(let clip): workflow.removeClipForJoin(clip: clip)
        }
    }

    /// One button, with the keys and the spoken hint that fit it.
    @ViewBuilder private func buttonView(_ button: JoinRefusalButton, plain: Bool = false) -> some View {
        // Return presses the default button; Escape presses Close.
        if !plain, button == box.defaultButton {
            Button(button.label) { press(button) }.keyboardShortcut(.defaultAction).accessibilityHint(button.hint)
        } else if !plain, button == .close {
            Button(button.label) { press(button) }.keyboardShortcut(.cancelAction).accessibilityHint(button.hint)
        } else {
            Button(button.label) { press(button) }.accessibilityHint(button.hint)
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            // The icon is decoration: the heading and reason carry the meaning.
            Image(systemName: box.icon).font(.title2).foregroundStyle(.orange).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                Text(box.title).font(.headline)
                Text(box.message).font(.callout).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                // Several problems: one numbered line for each, with its own buttons (D-566).
                ForEach(box.items, id: \.number) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text("\(item.number). \(item.message)").font(.callout).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                        HStack { ForEach(item.buttons, id: \.label) { buttonView($0, plain: true) } }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(item.spoken)
                }
                HStack { ForEach(box.buttons, id: \.label) { buttonView($0) } }
            }
            Spacer(minLength: 0)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.orange.opacity(0.12)))
        // VoiceOver reads the heading and the reason as one message, then the buttons.
        .accessibilityElement(children: .contain)
        .accessibilityLabel(box.spoken)
    }
}

/// Which Start or End box of the Joining list has the keyboard (D-540: a box's notes wait until it is left).
private struct JoinBoxFocus: Hashable {
    // The clip the box belongs to.
    let clip: UUID
    // True for the End box, false for the Start box.
    let end: Bool
}

/// Optional start and end times typed for one Joining clip.
private struct TrimTarget: Identifiable {
    // Which clip the trim player is for (Identifiable so a sheet can be driven by it).
    let id: UUID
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
struct WebOptimisedBadge: Decodable, Equatable {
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

/// Asks the worker how long clips play (`--clip-facts`, D-536). The decoding of the answer is JoinClipRows.decode, which a check tests.
enum ClipFactsReader {
    /// Runs the worker once for all the files, off the main actor so the window never waits.
    /// - Parameters:
    ///   - files: the clip files.
    ///   - script: the worker script.
    /// - Returns: each file's state by its path text; empty when the worker could not run, ended with an error or timed out.
    static func read(_ files: [URL], script: URL) async -> [String: ClipFactsState] {
        await Task.detached {
            // The worker is a child process of the system Python 3.
            let worker = Process()
            // Its standard output comes back through this pipe.
            let pipe = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B: no .pyc files; -X faulthandler: traceback on a crash; then the script, its mode flag and the file paths.
            worker.arguments = ["-B", "-X", "faulthandler", script.path, "--clip-facts"] + files.map(\.path)
            // The app's own environment for the worker.
            worker.environment = FFmpegChoiceSetting.workerBase()
            worker.standardOutput = pipe
            worker.standardError = FileHandle.nullDevice
            do { try worker.run() } catch { return [:] }
            // A stalled volume must not hang the reading for ever: stop the worker after 20 seconds for each file (at most two minutes).
            DispatchQueue.global().asyncAfter(deadline: .now() + min(20 * Double(files.count), 120)) { if worker.isRunning { worker.terminate() } }
            // Close our copy of the write end so reading reaches end-of-file when the worker exits.
            try? pipe.fileHandleForWriting.close()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            worker.waitUntilExit()
            // A failed worker gives no answers.
            guard worker.terminationStatus == 0 else { return [:] }
            return JoinClipRows.decode(data)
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


/// One picture shape of a recording that changes shape, counted from 1 in order of first appearance.
struct ShapeChoice: Decodable, Identifiable {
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
struct ProgrammeChoice: Decodable, Identifiable {
    // Channel (programme) number in the transport stream.
    let number: Int
    // Channel name from the stream's service information.
    let name: String
    // Identifiable by channel number.
    var id: Int { number }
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
struct PlannedOutput {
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
struct JoinSetup {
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
struct MetadataSetup {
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
    // The cover picture choice (keep, remove or a picture file) as it was when the job was added, so Edit brings it back.
    let cover: CoverChoice
}

/// Keeps an immutable snapshot of a job’s arguments and destination reservation.
struct QueuedRemux: Identifiable {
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
    /// What the file had changed for itself when the job was queued, so a stopped job comes back with it.
    var override: FileOverride? = nil
    /// The format the file was automatically given when the job was queued (kept apart from `override`).
    var automaticFormat: String? = nil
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
    /// Every Settings value the worker reads, as it was when the job was added, so changing Settings while the job waits does
    /// not change it (D-518). Nil for a job read back from a queue saved before this existed: it reads them when it runs.
    var frozenSettings: [String: String]? = Workflow.settingsEnvironment()
    /// For a job read back from the saved queue: the metadata edits as the worker reads them (the set-up itself is not kept).
    var savedEdits: String? = nil
    /// For a job read back from the saved queue (D-315): the record it came from, with the file facts it was saved with. The
    /// job is checked against them again just before it runs, and it cannot be edited, because the screens it was set up on are gone.
    var savedRecord: SavedJob? = nil
    /// For a Fix Streaming Layout job (D-596): every file it repairs, read once from the request text in `savedEdits`. Empty for every other kind.
    var layoutFiles: [URL] = []
    /// Whether the job was read back from the saved queue.
    var restored: Bool { savedRecord != nil }
    /// The metadata edits the worker is given, from the set-up or from the saved queue.
    var workerEdits: String? { metadataSetup?.edits ?? savedEdits }
    /// The Auro setting the worker is given: the one frozen when the job was added.
    var protects: Bool { joinSetup?.protectsUnchecked ?? metadataSetup?.protectsUnchecked ?? protectsUncheckedFrozen }
    /// The word for the kind in the Run Log banner.
    var kind: String { jobKind.bannerWord }
    /// Every file the job reads.
    var inputs: [URL] { jobKind == .join ? joinInputs : jobKind == .layoutFix ? layoutFiles : [source] }
    /// What the job reads, and what it moves to the Trash or replaces, for the clash and order rules.
    /// A layout fix replaces every one of its files, so they are listed as both read and replaced and the clash rules protect them.
    var files: QueueFiles {
        if jobKind == .layoutFix { return QueueFiles(inputs: layoutFiles, removes: layoutFiles) }
        return QueueFiles(inputs: inputs, removes: trashesSourceAfterExport || replacesOriginal ? [source] : [])
    }
    /// The row's first line, and the same in words for VoiceOver.
    var rowTitle: String { jobKind.rowTitle(source: DiscRules.shownName(ofInput: source.path), clips: jobKind == .layoutFix ? layoutFiles.count : joinInputs.count, output: outputName) }
    var spokenTitle: String { rowTitle.replacingOccurrences(of: " → ", with: ", saved as ") }
    // Name shown in the queue: the file the job works on, or the new file's name for a join.
    var name: String {
        if jobKind == .layoutFix { return LayoutFix.files(layoutFiles.count) + " in " + (outputName.isEmpty ? "this Mac" : outputName) }
        return jobKind == .join || jobKind == .discSave ? outputName : source.lastPathComponent
    }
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
                 aacLevel: frozenAudio?.aacLevel, frozenEnvironment: frozenSettings)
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
                  frozenAudio: FrozenAudio(record), frozenSettings: record.frozenEnvironment, savedEdits: record.metadataEdits, savedRecord: record)
        // A layout fix keeps its file list in the request text; it is read once here (D-596).
        if kind == .layoutFix { layoutFiles = LayoutFix.files(inRequest: record.metadataEdits) }
        // The pictures its chapters use must survive: keep the folder on the job and tell the sweep it is in use.
        if let path = QueueRestore.pictureFolder(of: record) {
            restoredPictureFolder = URL(fileURLWithPath: path, isDirectory: true)
            ChapterPictureFolder.markOpen(named: restoredPictureFolder!.lastPathComponent)
        }
    }
}

/// A job that stopped after its copy because a detail was not on the agreed list. Nothing was saved. The person
/// can look at the details and run it again without them (D-113).
struct StoppedReview: Identifiable {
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
struct MetadataDocument: Decodable, Identifiable {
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
    // The cover picture request (D-544): remove or replace; nil (left out) for no change.
    var cover: CoverRequest? = nil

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

    /// The space on the drive holding `path`, as text (D-633); nil on any failure. `nonisolated` lets it run off the main actor.
    private nonisolated static func read(_ path: String?) -> String? {
        path.flatMap { ClearableSpace.label(forPath: $0) }
    }
}

/// Coordinates the native queues, file selection, worker processes and results on the main actor.
@MainActor
final class Workflow: ObservableObject, ListUndoSource {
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
    @Published fileprivate var chapterTarget: ChapterTarget? { didSet { syncClaims(); questionGateMayHaveOpened() } }
    @Published var editedChapters: [URL: ChapterDocument] = [:]
    // The per-file choice "make pictures for chapters without one" from the chapter editor (D-370); absent means the setting. Not remembered for other files.
    @Published var chapterPictureChoice: [URL: Bool] = [:]
    // For each file, the chapters whose automatic blank removal the person undid (D-394); not shown, so not published.
    fileprivate var blankMemories: [URL: BlankRemovalMemory] = [:]
    // The shapes of the Undo snapshots (ListUndo.swift) for this app's own types (D-534).
    typealias UndoFile = FileMemory<QueueInspection, FileOverride, ChapterDocument, BlankRemovalMemory>
    typealias UndoJob = JobMemory<QueuedRemux, [SavedFile]>
    typealias UndoStep = ListUndoEntry<UndoFile, UndoJob>
    // The steps Command-Z can bring back: Clear Input Files, a removed row and a removed waiting job. Their edited chapter picture folders are
    // kept while a step is here (chapterFolderInUse), and let go when the step drops, on quit, or once it is undone (D-534).
    @Published private(set) var listUndo = ListUndoStack<UndoStep>()
    // The file whose metadata is shown on the Metadata tab.
    @Published fileprivate var metadataSource: URL?
    // Status line under the Metadata tab.
    @Published fileprivate var metadataStatus = "" {
        // A failure in the Metadata tab's own work opens that tab's Run Log (D-560); every failure message points to it.
        didSet { if metadataStatus.contains("See the Run Log") { openRunLog(forTab: "metadata") } }
    }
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
            // A refusal said about the old format no longer applies.
            joinRefusalBox = nil
            // The old start notes no longer apply to the new format.
            joinStartNotes = [:]
        }
    }
    // What the last comparison said about where each clip's chosen start falls.
    @Published fileprivate var joinStartNotes: [UUID: String] = [:]
    // The clips to join, in order.
    @Published fileprivate var joinList: [JoinClip] = [] {
        didSet {
            // Any change to the list invalidates the start notes, and a refusal said about the old list.
            joinStartNotes = [:]
            joinRefusalBox = nil
            // An empty list forgets the name the person typed.
            if joinList.isEmpty { joinTypedName = nil }
        }
    }
    // Just the file URLs of the clips.
    fileprivate var joinSources: [URL] { joinList.map(\.url) }
    // The clip highlighted in the list.
    @Published fileprivate var joinSelection: UUID?
    // The clip open in the trim player.
    @Published fileprivate var trimming: TrimTarget? { didSet { questionGateMayHaveOpened() } }
    // Start and End typed for each clip.
    @Published fileprivate var joinRanges: [UUID: ClipRange] = [:] {
        // Only a real change clears the start notes, and the notes of a refused Time/Frame switch (they described the text as it was).
        didSet { if joinRanges != oldValue { joinStartNotes = [:]; joinSwitchNotes = [:] } }
    }
    // What was first typed in each clip's Start and End boxes, with the unit it was typed in, so switching Time/Frame converts from it (D-540, #452).
    // The boxes' own text (joinRanges) is what the job sends; a range here is used only while its text still matches the boxes (TypedRange.synced).
    @Published fileprivate var joinTyped: [UUID: TypedRange] = [:]
    // Why a Time/Frame switch was refused, for each clip that could not be converted; shown under that clip's boxes.
    @Published fileprivate var joinSwitchNotes: [UUID: TrimNotes] = [:]
    // True while a Time/Frame switch is reading the clips' pictures, so a second pick is ignored until it finishes.
    fileprivate var switchingTrimUnit = false
    // An optional section for each file of the Remux list (D-154), and the file open in the trim player.
    @Published var remuxRanges: [URL: ClipRange] = [:]
    @Published var trimmingRemux: RemuxTrimTarget? { didSet { questionGateMayHaveOpened() } }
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
    // What the worker said about each joined clip's playing time (D-536); a file missing here has not been asked about yet.
    @Published fileprivate var joinClipFacts: [URL: ClipFactsState] = [:]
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
    /// The details the finished join was agreed to leave out (b110 A6); empty when none.
    @Published fileprivate var joinedAgreed: [LossItem] = []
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
    /// The Stop button's hold on the worker of a join check that is not made beside a queue; nil when none runs.
    private var joinCheckStop: SeparateStop?
    // The Metadata tab is reading a file in its own process while a queue runs.
    @Published fileprivate var metadataReading = false
    // The join said that an exact start failed.
    private var joinWarned = false
    // Something to know about the current join that needs no approval.
    @Published fileprivate var joinInformation: [String] = []
    // The box shown in the Joining tab when a join check was refused (D-539); nil when nothing is refused.
    @Published fileprivate var joinRefusalBox: JoinRefusalBox?
    // The review window of a join (D-522): every question of the check in one place. Nil when none is open.
    @Published fileprivate var joinReview: JoinReviewModel?
    // Runs the last join check again exactly as it was started (same entry point, same follow-up), so "Use MKV" re-checks without queueing twice (D-523).
    private var joinRerun: (() -> Void)?
    /// Whether the stored re-run was made beside a running queue (Add to Queue); only such a re-run may start while a queue runs.
    private var joinRerunBesideQueue = false
    // The refusal box waiting for `stopJoin` to show it, once the busy flags have been let go.
    private var refusalBoxToShow: JoinRefusalBox?
    // True while "Check Clips" is the check being made (it ends in one line and writes nothing, D-535).
    @Published fileprivate var checkingClipsOnly = false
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
    /// Where a disc save really put its file, and the one-line note it gave (for example why the save became an MKV), from the
    /// worker's MEEDYA_DISC_SAVED line with this run's token.
    private var discSavedByWorker: (path: String, note: String?)?
    /// What a Fix Streaming Layout run said when it ended (the worker's result line, with this run's token), or nil (D-596).
    private var layoutResultByWorker: LayoutFix.Result?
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
        if trimming != nil || trimmingRemux != nil || editor != nil { return "a window for a file is open" }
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
    /// How many reads of chosen or dropped items are going on; adding is blocked until the last one ends (D-531).
    private var pendingIntakes = 0
    /// Counts the showings of the quiet line, so an old clearing timer never clears a newer line.
    private var droppedNoteShowing = 0
    /// The one quiet line naming what was skipped by the last add, shown under the tabs on every tab (D-546). Nil when there is none.
    @Published var droppedNote: String?
    /// The Input Files row that is selected (a click or the arrow keys); Delete removes it and Command-I shows its Properties (D-533).
    @Published var selectedSource: URL?
    /// The row the keyboard moved the selection to, which then takes the keyboard focus so the next arrow key works.
    @Published var keyboardFocusRow: URL?
    // Set once the helper tools have been checked.
    private var toolsChecked = false
    // Files whose inspection failed.
    @Published private(set) var inspectionFailures: [URL] = []
    /// Why each failed file could not be read, kept per file so its row can show the reason (D-520). The full text is in the Run Log.
    @Published private(set) var failureReasons: [URL: String] = [:]
    /// Files still waiting to be read or being read. A file leaves this set the moment its result arrives (D-526).
    @Published private(set) var unreadFiles: Set<URL> = []
    /// The line shown while files are read, for example "Reading holiday.mkv (3 of 20)…", or nil when nothing is being read (D-526).
    @Published private(set) var readingNote: String?
    /// True after Stop Reading was pressed, until the read has wound down.
    @Published private(set) var stoppingReading = false
    /// The worker process this app started to read one file; Stop Reading ends only this one, by its handle (D-526).
    private var readingWorker: Process?
    // The status line at the bottom of the window.
    @Published private(set) var status = "Add video or audio files to begin."
    // The Run Log in memory is bounded, whoever adds to it; the worker's own log file has every line.
    // The Run Log text (bounded in memory).
    @Published private(set) var transcript = "" {
        didSet {
            // An emptied log starts a new join attempt, so a line is shown once for each attempt (D-561).
            if transcript.isEmpty { logRepeats.startAttempt(); return }
            // The header goes in front of the first text of a new log, and the home folder is written as "~" in what was added (D-561).
            // The header is built once for each log (when its first text goes in), and kept apart so trimming never loses it (#733).
            if oldValue.isEmpty { logHeader = Self.runLogHeader() }
            var text = RunLogText.tidied(old: oldValue, new: transcript, header: logHeader, home: NSHomeDirectory())
            // If the log grew past its limit, replace it with the shortened version.
            if (text ?? transcript).utf8.count > BoundedLog.limit { text = BoundedLog.shortened(text ?? transcript) }
            if let text { transcript = text }
        }
    }
    /// The header of the current log, kept apart from the text (#733).
    fileprivate var logHeader = ""
    /// Which lines of the current join attempt were shown already (D-561); a line shows once for each attempt.
    fileprivate var logRepeats = RunLogText.Repeats()
    /// The header of a new Run Log, made when the first text goes in (D-561). It never holds a computer name or a user name.
    private static func runLogHeader() -> String {
        var size = 0
        sysctlbyname("machdep.cpu.brand_string", nil, &size, nil, 0)
        var chip = [CChar](repeating: 0, count: max(size, 1))
        if size > 0 { sysctlbyname("machdep.cpu.brand_string", &chip, &size, nil, 0) }
        let version = ProcessInfo.processInfo.operatingSystemVersion
        let macOS = "\(version.majorVersion).\(version.minorVersion)" + (version.patchVersion > 0 ? ".\(version.patchVersion)" : "")
        let folder = Bundle.main.executableURL?.deletingLastPathComponent()
        return RunLogText.header(RunLogText.Facts(version: appVersionDetail, isPlus: folder.map { FFmpegSide.plusSuffix(inFolder: $0) } ?? false,
                                                  macOS: macOS, chip: String(cString: chip), date: Date()))
    }

    /// Appends text to the Run Log; the didSet on `transcript` then enforces the size limit.
    fileprivate func appendToTranscript(_ text: String) {
        // The time at the start of every line, when the person chose it in Settings (off by default, D-561).
        transcript.append(UserDefaults.standard.bool(forKey: RunLogDockRules.timesKey) ? RunLogDockRules.timed(text, at: Date()) : text)
    }
    /// Bumped when something asks for a tab's Run Log to be looked at, so a dock that is on screen reads its folding again (D-560).
    @Published fileprivate(set) var runLogAttention = 0
    /// Opens a tab's Run Log after a failure in that tab's own work (D-560). The folding is remembered, so a dock that is not on screen opens too.
    /// - Parameter tab: one of `RunLogDockRules.tabs`.
    fileprivate func openRunLog(forTab tab: String) {
        guard RunLogDockRules.tabs.contains(tab), RunLogDockRules.folded(tab, in: UserDefaults.standard) else { return }
        RunLogDockRules.setFolded(false, tab: tab, in: UserDefaults.standard)
        runLogAttention += 1
    }
    /// "Copy" on the Run Log bar: the whole log.
    func copyLog() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(transcript, forType: .string)
    }
    /// What the Run Log bar's buttons do.
    var runLogActions: RunLogActions { RunLogActions(copy: copyLog, copyForSupport: copyForSupport, openLogs: openLogs) }
    /// The worker's own log file for the job now running, read from its "Run log: <path>" line; nil until it says.
    fileprivate var workerLogPath: String? = nil
    // Whether the Run Log scrolls to follow new lines.
    @Published var followLog = true
    // Files in the Remux list.
    @Published private(set) var sources: [URL] = []
    // Waiting jobs keep their prepared destinations and settings even when defaults change.
    @Published private(set) var pendingJobs: [QueuedRemux] = [] { didSet { scheduleClaimSync(); scheduleQueueSave() } }
    // The job running now.
    @Published private(set) var activeJob: QueuedRemux? { didSet { scheduleClaimSync(); scheduleQueueSave() } }
    // The jobs of a single file's run that have not started yet; they are not in the waiting list, but their chapter pictures must stay (#553 item 2).
    private var aloneNext: [QueuedRemux] = []
    /// Jobs that stopped for a detail that was not on the agreed list, waiting for a person to look (D-113).
    @Published private(set) var stoppedReviews: [StoppedReview] = [] { didSet { scheduleQueueSave() } }
    /// Files whose catalog lookup was held for review, to resolve once the run has finished (D-216).
    @Published private(set) var heldLookups: [HeldLookup] = []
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
    /// The status line's words while a question or the next job waits behind a window of the app that is open (D-528).
    private static let editorWaitStatus = "Waiting for you: close the editor to continue"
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
    @Published private(set) var finishedJobs: [FinishedJob] = [] { didSet { scheduleQueueSave() } }
    /// The job behind each failed row, so Put Back in Queue can bring it back as it was added (D-378).
    @Published private(set) var failedJobShelf = FailedJobShelf<QueuedRemux>() { didSet { scheduleQueueSave() } }
    /// The worker's last "<step> failed: <reason>" line for the job now running; the failed row says why from it.
    fileprivate var lastFailedLine: String? = nil
    /// The refusal line the running join job sent when it failed (b110, A1); the box and the failed row say its reason.
    fileprivate var lastJoinRefusal: JoinRefusal? = nil
    /// The warning lines of the job now running, counted in its closing summary (D-561).
    fileprivate var jobWarnings: [String] = []
    /// What the worker said about how this job ended (its MEEDYA_RUN_SUMMARY line); never shown as text, used for the closing summary.
    fileprivate var workerRunSummary: RunSummaryLine? = nil
    /// Input sizes already looked up, so every progress update does not ask the disk again.
    private var sourceSizes: [URL: Double] = [:]
    // Progress of the whole run.
    private var queueProgress: QueueRunProgress?
    // Reservations prevent two prepared jobs from claiming the same output path.
    private var reservedDestinations: Set<String> = []
    // Inspection result for each listed file.
    @Published private(set) var inspections: [URL: QueueInspection] = [:]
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
    /// Batch defaults for new files. They start from what the person chose last time, else My Defaults, over the Settings and
    /// built-in values; everything except choices that trash or replace originals is remembered as it changes (D-525).
    @Published var options = QueueOptions.startingBatch() {
        // Property observer: runs after every change to the Batch Defaults. Only what changed is remembered, never the app's own
        // assignments (those happen while `rememberingPaused` is set), so untouched values still follow Settings (D-518).
        didSet {
            if !rememberingPaused { BatchMemory.live.recordChanges(from: oldValue.batchChoices, to: options.batchChoices) }
        }
    }
    /// True while the app itself (not the person) sets the Batch Defaults, so nothing is remembered from it.
    private var rememberingPaused = false
    /// Sets the Batch Defaults from the app's own logic without remembering anything.
    private func setOptionsQuietly(_ change: (inout QueueOptions) -> Void) {
        rememberingPaused = true
        var copy = options
        change(&copy)
        options = copy
        rememberingPaused = false
    }
    /// Stores the current Batch Defaults as My Defaults, the starting point for new batches (D-525).
    /// Only what the person changed is saved, so the rest keeps following Settings.
    func saveMyDefaults() { BatchMemory.live.saveAsMine(BatchMemory.live.startingChoices() ?? BatchChoices()) }
    /// Returns the Batch Defaults to My Defaults, or to the Settings and built-in values when none were saved (D-525).
    /// Per-file options are not touched. Replacing and trashing originals come back to their Settings values.
    func resetBatchDefaults() { let fresh = QueueOptions.resetBatch(); setOptionsQuietly { $0 = fresh } }
    /// The names of the yes/no Batch Defaults choices that differ from the Settings and built-in values (D-518, D-525).
    var batchChoicesDifferingFromSettings: Set<String> {
        BatchMemory.differing(options.batchChoices, from: QueueOptions().batchChoices)
    }
    /// What each file changed for itself: only those options, never a full copy, so later changes to Batch Defaults still reach
    /// every option the file did not change (D-518). Read through `effectiveOptions(for:)`.
    @Published var overrides: [URL: FileOverride] = [:]
    /// The format given to a file automatically because the batch format could not hold it. Kept apart from `overrides` so it never
    /// makes the file "Custom"; a format the person picks for the file wins over it.
    @Published var automaticFormats: [URL: String] = [:]
    // Per-file ALAC donor choices.
    @Published var alacOverrides: [URL: [String: Int]] = [:]
    // The install offer could not be put at launch because the app was busy: said in a bar until chosen or dismissed.
    @Published var pendingInstallOffer = false
    // The time left for the work now running, from what the worker reports (D-146).
    @Published fileprivate var estimator: ProgressEstimator?
    // Working folders of interrupted jobs that the worker found and did not clear, waiting to be offered.
    fileprivate var leftovers: [Leftover] = []
    // True while the leftover-folder question is open, so it is not asked twice.
    private var presentingLeftovers = false
    // The names typed for files in the list, without extensions. A file without one gets its default name.
    @Published var customNames: [URL: String] = [:]

    // The per-file options editor that is open, if any.
    @Published var editor: QueueEditorSelection? { didSet { questionGateMayHaveOpened() } }
    // Working copy of options being edited in the editor, applied on confirmation.
    @Published var draft = QueueOptions()
    /// The "Use for Other Files…" sheet opened from a file's row menu (D-532): the file whose saved changes are copied.
    @Published var copyOfferFromMenu: QueueEditorSelection?

    /// The union of what every inspected file contains (for example "video", "audio", "subtitle"); decides which option groups are worth showing.
    var mediaTypes: Set<String> {
        // flatMap flattens each file's capability list into one sequence; Set removes duplicates.
        Set(inspections.values.flatMap(\.capabilities))
    }
    /// The options a file really has: Batch Defaults, then an automatic format if one was given, then only what the person changed
    /// for this file (OptionResolver, D-518). Every place that needs a file's options asks here, never at `overrides` directly.
    func effectiveOptions(for source: URL) -> QueueOptions {
        // The automatic format, as a closure that sets it, or nil when the file has none.
        let automatic: ((inout QueueOptions) -> Void)? = automaticFormats[source].map { format in { $0.format = format } }
        return OptionResolver.resolve(batch: options, override: overrides[source], automatic: automatic, fields: QueueOptions.fields)
    }

    /// Remember what the person chose in the Edit Options sheet: the options changed earlier plus those changed in the sheet.
    /// `chosen` is the sheet's whole working copy; only the options that differ from what the sheet started with are added.
    /// `nil` is "Use Batch Defaults": the file's own choices and its automatic format are both let go.
    func saveOptions(_ chosen: QueueOptions?, for source: URL) {
        // Use Batch Defaults: forget everything this file had.
        guard let chosen else {
            overrides[source] = nil
            automaticFormats[source] = nil
            return
        }
        // What the sheet started from (it does not change while the sheet is open).
        let before = effectiveOptions(for: source)
        // No record at all when nothing is changed, so the file shows "Batch Defaults".
        overrides[source] = OptionResolver.recorded(earlier: overrides[source], before: before, after: chosen, fields: QueueOptions.fields)
    }

    /// The record "Use for Other Files…" copies from one file: the changes the sheet would save (when the sheet is open, `chosen` is its
    /// working copy), or the file's saved changes when called from the row menu (`chosen` nil). Nil when nothing is changed (D-532).
    func recordToCopy(from source: URL, chosen: QueueOptions? = nil) -> FileOverride? {
        // From the row menu: what the file already has.
        guard let chosen else { return overrides[source] }
        // From the sheet: the same record Save for This File would make.
        return OptionResolver.recorded(earlier: overrides[source], before: effectiveOptions(for: source), after: chosen, fields: QueueOptions.fields)
    }

    /// The other listed files that could receive options, with whether each has been read yet (an unread file cannot be checked).
    func filesForOptionCopy(excluding source: URL) -> [(file: URL, ready: Bool)] {
        sources.filter { $0 != source }.map { ($0, inspections[$0] != nil) }
    }

    /// Copy one file's own changes onto the chosen files (D-532). Each file keeps its own earlier changes except where a copied one
    /// replaces them. Track-tied choices are never copied, and a format a file cannot hold is left out for that file.
    /// - Returns: for each file, the names (in plain words) of the changes that were left out, only for files where something was.
    @discardableResult
    func copyOptions(_ record: FileOverride, to targets: [URL]) -> [URL: [String]] {
        var leftOut: [URL: [String]] = [:]
        for target in targets {
            // Whether this file can have the copied format.
            let canHoldFormat: Bool = {
                guard let info = inspections[target] else { return false }
                return info.formats(for: effectiveOptions(for: target)).contains(record.values.format)
            }()
            let result = OptionResolver.carried(from: record, onto: overrides[target], fields: QueueOptions.fields) { name, values in
                QueueOptions.isTiedToOwnTracks(name, values) || (name == "format" && !canHoldFormat)
            }
            overrides[target] = result.record
            // A copied format replaces an automatic one, as a format the person picked does.
            if let record = result.record, record.changed.contains("format") { automaticFormats[target] = nil }
            // Only the file-specific refusals are worth telling per file; track-tied ones are told once in the sheet.
            let said = result.leftOut.filter { !QueueOptions.isTiedToOwnTracks($0, record.values) }
            if !said.isEmpty { leftOut[target] = said.compactMap { QueueOptions.optionLabels[$0] } }
        }
        // One plain line in the status bar.
        status = "Copied the options to \(targets.count) \(targets.count == 1 ? "file" : "files")."
            + (leftOut.isEmpty ? "" : " Left out where the file cannot have them: " + leftOut.map { $0.key.lastPathComponent + " (" + $0.value.joined(separator: ", ") + ")" }.joined(separator: "; ") + ".")
        return leftOut
    }

    /// The tooltip of the "Custom" badge: what this file changed compared with Batch Defaults (D-532).
    func customTooltip(for source: URL) -> String {
        // No changes: the badge says Batch Defaults and needs no explanation here.
        guard let record = overrides[source] else { return "This file follows Batch Defaults." }
        let names = OptionResolver.changedNames(record, fields: QueueOptions.fields).compactMap { QueueOptions.optionLabels[$0] }
        return "Differs from Batch Defaults: " + names.joined(separator: ", ") + "."
    }

    /// Give a file a different format automatically (the batch format cannot hold it, or the person accepted a lossless format
    /// in the loss dialog). It never counts as a custom choice; a format the person had picked for the file is let go so this one applies.
    func switchFormatAutomatically(_ source: URL, to format: String) {
        // The new format.
        automaticFormats[source] = format
        // A format the person picked earlier would hide it, so that one choice is dropped.
        if var record = overrides[source], record.changed.contains("format") {
            record.changed.remove("format")
            overrides[source] = record.isEmpty ? nil : record
        }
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
            BatchFile(name: source.lastPathComponent, usesDefaults: overrides[source] == nil && automaticFormats[source] == nil,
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
            BatchFile(name: source.lastPathComponent, usesDefaults: overrides[source] == nil && automaticFormats[source] == nil,
                      facts: inspections[source].map { $0.optionFacts(trimmed: trimRange(source) != nil) })
        }
        return OptionRules.addScopeOffer(files: files)
    }
    /// Formats at least one listed file can have.
    /// Output formats that at least one listed file can have, in the order of MediaTypes.outputs; all formats when no file is inspected yet.
    fileprivate var batchFormats: [String] {
        // Union of the formats each inspected file can produce under the current batch options.
        let usable = Set(inspections.values.flatMap { $0.formats(for: options) })
        // While the files are still being read nothing is known, so offer the video formats only (sound-only formats would make the row too wide, #709); otherwise keep only the usable ones, in canonical order.
        return inspections.isEmpty ? MediaTypes.outputs.filter { !MediaTypes.audioOutputs.contains($0) } : MediaTypes.outputs.filter(usable.contains)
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
                  let info = inspections[url], overrides[url] == nil, automaticFormats[url] == nil, info.blocker(for: options) != nil,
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
                // Otherwise give just this file the usable format, kept apart from the person's own choices, leaving the batch (and other files) alone.
                automaticFormats[url] = format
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
    /// The files of the jobs that wait or are stopped for review (not the running one), for the file-use rules (D-528).
    private var waitingFiles: [QueueFiles] { pendingJobs.map(\.files) + stoppedReviews.map(\.job.files) }

    /// True when Trim and Chapters of the input list may be used: nothing runs, or a queue runs (D-528). A job run from a tab does not count.
    var editsAllowedNow: Bool { !running || queueRunning }

    /// Why a listed file may not be opened for Trim or Chapters now, or nil: the running job uses it, or a waiting or running job
    /// would move it to the Trash or replace it (D-528). `replacing` is true for the editor that rewrites the file itself.
    func fileUseRefusal(_ file: URL, replacing: Bool) -> String? {
        FileUseRules.openRefusal(file: file, running: activeJob?.files, waiting: waitingFiles, replacing: replacing)
    }

    /// Says a refusal on the status line and in the Run Log.
    private func sayRefusal(_ words: String) {
        status = words
        transcript.append(words + "\n")
    }

    /// Opens the Trim window of the input list on a file, unless a job of the queue uses it (D-528).
    func openTrim(of source: URL) {
        guard editsAllowedNow else { return }
        if let words = fileUseRefusal(source, replacing: false) { sayRefusal(words); return }
        trimmingRemux = RemuxTrimTarget(clip: JoinClip(url: source))
    }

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

    /// Clear the done and stopped rows. The failed jobs are kept, with their Put Back buttons (D-632).
    func clearFinished() { finishedJobs = FinishedRows.failed(finishedJobs) }

    /// Forget the failed jobs; they can no longer be put back. No file is changed.
    func clearFailed() {
        finishedJobs = FinishedRows.others(finishedJobs)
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
                    let row = FinishedJob(name: job.name, state: .failed, note: kept.note, logPath: kept.logPath)
                    finishedJobs.append(row)
                    failedJobShelf.keep(job, forRow: row.id)
                }
            }
            if !settled.waiting.isEmpty || !settled.failed.isEmpty || cameBack > 0 {
                status = (settled.waiting.isEmpty ? "" : "\(settled.waiting.count) \(settled.waiting.count == 1 ? "job" : "jobs") from last time \(settled.waiting.count == 1 ? "is" : "are") waiting in the queue. Nothing starts until you press Run Queue. ")
                    + (settled.failed.isEmpty ? "" : "\(settled.failed.count) \(settled.failed.count == 1 ? "job" : "jobs") from last time could not be brought back: see Failed Jobs. ")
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
                failedJobShelf.job(forRow: row.id).map { SavedPutBack(job: record($0), note: row.note, logPath: row.logPath) }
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
            tellAboutQueueAdd(QueueJobRules.clashMessage(file), beside: true)
            return
        case .nameTaken:
            tellAboutQueueAdd("Another waiting job already saves under the name \(job.outputName). Remove that job first, then put this one back.", beside: true)
            return
        case .allowed:
            break
        }
        // The file may now be in use by another copy of the app or by an editor open on it, as for a new job.
        if let words = claimRefusal(claimWants(job)) {
            tellAboutQueueAdd(words, beside: true)
            return
        }
        // Back at the end of the waiting list, its name kept again; the row no longer offers the button.
        reservedDestinations.insert(job.destinationKey)
        // Put back is adding it again: its files are looked at afresh (D-400), also for a job read back from the saved queue.
        addedFacts[job.id] = nil
        if let record = job.savedRecord { job.savedRecord?.inputs = record.inputs.map { FileFacts.live.saved($0.path) } }
        pendingJobs.append(job)
        failedJobShelf.release(row: row)
        // The old Failed row goes too: the job now shows as waiting, and a new failure gets one new row (D-632).
        finishedJobs = FinishedRows.without(row, in: finishedJobs)
        // Said on screen too: the job goes to the end of the waiting list, which may be out of view.
        let words = FinishedRows.putBackWords(name: job.name, failedLeft: FinishedRows.failed(finishedJobs).count)
        showDroppedNote(words)
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [
            .announcement: words,
            .priority: NSAccessibilityPriorityLevel.high.rawValue])
        // A queue is running: the bar and the "n of m" line count the longer queue.
        if queueRunning { updateQueueProgress() }
    }

    /// The closing summary of a job for the Run Log (D-561): how it ended, what was saved, why it failed, what to do next, the warnings.
    fileprivate func runLogSummary(outcome: JobBanner.Outcome, job: QueuedRemux, seconds: TimeInterval, reason: String?, savedPath: String?) -> String {
        let mapped: RunLogText.Outcome
        switch outcome {
        case .done: mapped = .done
        case .failed: mapped = .failed
        case .stopped: mapped = .stopped
        case .stoppedForReview: mapped = .stoppedForReview
        }
        var facts = RunLogText.Summary(outcome: mapped, seconds: seconds)
        if let savedPath {
            facts.savedName = URL(fileURLWithPath: savedPath).lastPathComponent
            facts.savedBytes = ((try? FileManager.default.attributesOfItem(atPath: savedPath))?[.size] as? NSNumber)?.int64Value
            // The file could not be measured here: the worker measured it when it finished.
            if facts.savedBytes == nil { facts.savedBytes = workerRunSummary?.files.first { $0.path == savedPath }?.bytes }
        }
        // No reason was worked out from the lines: the worker's own is used.
        let reason = (reason == nil || reason == FailureReason.fallback) && workerRunSummary?.result == "failed" ? (workerRunSummary?.reason ?? reason) : reason
        if let reason, reason != FailureReason.fallback {
            facts.reason = reason.hasPrefix("Failed. ") ? String(reason.dropFirst("Failed. ".count)) : reason
            if job.jobKind == .join, FailureReason.suggestsMKV(reason), let format = job.joinSetup?.format, format.lowercased() != "mkv" {
                facts.next = RunLogText.nextUseMKV
            }
        }
        facts.warnings = jobWarnings
        return RunLogText.summary(facts)
    }

    /// "Copy for Support" (D-561): the header and the newest job of the Run Log on the clipboard, with the home folder written as "~".
    func copyForSupport() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(RunLogText.supportText(transcript: transcript, home: NSHomeDirectory(),
                                                              bannerRule: JobBanner.rule, titleStart: JobBanner.titleStart, header: logHeader), forType: .string)
    }

    /// Whether a failed Queue row offers "Put Back as MKV": a join set up as MP4 or MOV whose reason says MKV would work, and whose set-up
    /// (clips, trims, name) is still kept (b110, A1; D-523).
    func canPutBackAsMKV(row: UUID) -> Bool {
        guard let job = failedJobShelf.job(forRow: row), let setup = job.joinSetup, setup.format.lowercased() != "mkv",
              let finished = finishedJobs.first(where: { $0.id == row }) else { return false }
        return FailureReason.suggestsMKV(finished.note)
    }

    /// "Put Back as MKV" on a failed join: the join comes back in the Joining tab as MKV with its clips, trims and name, and is checked and
    /// queued again at once, as a join held for its sound drift does (D-523).
    func putBackAsMKV(row: UUID) {
        guard canPutBackAsMKV(row: row), let job = failedJobShelf.job(forRow: row) else { return }
        guard !running, !joinTabLocked else {
            tellAboutQueueAdd("Wait for the running jobs to finish, then put this join back as MKV.", beside: true)
            return
        }
        // The job itself is not altered; the Joining tab is set up afresh. If the person keeps the clips already there, nothing changes.
        guard editJoinJob(job, format: "mkv") else { return }
        failedJobShelf.release(row: row)
        finishedJobs = FinishedRows.without(row, in: finishedJobs)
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
            return inspection.blocker(for: effectiveOptions(for: source)) == nil && trimBlocker(source) == nil
        }
    }

    // Heading shown above the progress bar; read-only outside this class.
    @Published private(set) var progressLabel = "Queue Progress"

    /// True when the start button may be pressed (D-529): idle, not reading, and at least one listed file is ready. With several files
    /// the ready ones are queued and the queue starts; the others stay listed with their own notes.
    var canRemuxAllNow: Bool {
        // Every condition must hold, so the button never starts while a queue run or inspection is in progress.
        !running && !inspecting && !runnable.isEmpty
    }

    /// The start button's name: "Remux Now" for one file with nothing waiting, otherwise "Remux All Now (3)" (D-529).
    var remuxAllNowLabel: String { RemuxAllNow.label(listed: sources.count, ready: runnable.count, waiting: pendingJobs.count) }

    /// The start button's tooltip: why it is grey, or what it does and that waiting jobs run too (D-529).
    var remuxAllNowHelp: String {
        RemuxAllNow.help(running: running, inspecting: inspecting, listed: sources.count, ready: runnable.count, waiting: pendingJobs.count)
    }

    /// Why a listed file was not queued by the start button, for its row note. Cleared when the file is queued or the button is pressed again.
    @Published var notQueuedReasons: [URL: String] = [:]

    /// Return alternate ALAC donors only when the current options can use them.
    /// Groups are the alternative audio sources the person can pick from for the ALAC output.
    func alacGroups(for source: URL) -> [ALACSourceGroup] {
        // The file's own options if it has any, else the batch options.
        let selected = effectiveOptions(for: source)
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
        let selected = effectiveOptions(for: source)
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
    func trimLine(_ source: URL) -> String? {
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
        let stored = effectiveOptions(for: source)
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
        return effectiveOptions(for: source).skippedDolbyVisionNote(for: inspection)
    }

    /// Open a native picker and remember the last directory the choice came from.
    /// Returns exactly what was chosen (files and, where several may be chosen, folders); the shared intake sorts it (D-531, D-546).
    /// Empty when cancelled.
    private func pickMedia(multiple: Bool, types: [String] = MediaTypes.fileTabs) -> [URL] {
        // NSOpenPanel is the standard file-chooser.
        let picker = NSOpenPanel()
        // Title names the formats allowed for the calling tab.
        picker.title = types == MediaTypes.video ? "Choose MKV, MP4, M4V or MOV files"
            : types == MediaTypes.fileTabs ? "Choose MKV, MP4, M4V, MOV or television recording files"
            : types == LayoutFix.typeList ? "Choose MP4, M4V, M4A or MOV files, or folders of them"
            : types == MediaTypes.joinTypes ? "Choose MKV, MP4, M4V, MOV, television recording or DVD and camcorder (VOB, MPG, MOD, TOD) files"
            : "Choose video or audio files"
        // Files, and folders where several things may be chosen (a folder adds the media in it).
        picker.canChooseFiles = true
        picker.canChooseDirectories = multiple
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
        // Remember where the last choice lives for next time (a chosen folder is remembered as itself).
        if let last = picker.urls.last {
            // Store its folder path.
            let isFolder = (try? last.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
            defaults.set((isFolder ? last : last.deletingLastPathComponent()).path, forKey: key)
        }
        // Return the choice in the order chosen.
        return picker.urls
    }

    /// Open the picker and keep only files of the allowed types, for the places that take plain file lists.
    private func selectMedia(multiple: Bool, types: [String] = MediaTypes.fileTabs) -> [URL] {
        // Keep only files of the allowed types (the panel can return others if the person typed a path).
        pickMedia(multiple: multiple, types: types).filter { isSupportedMedia($0, types) }
    }

    /// Which file types each tab takes, and how the note words them (D-546).
    private func intakeRules(for target: WorkflowTab) -> (types: [String], word: String) {
        switch target {
        case .joining: return (MediaTypes.joinTypes, "video that Joining can use")
        case .metadata: return (MediaTypes.fileTabs, "video that Metadata can read")
        default: return (MediaTypes.all, "video or sound")
        }
    }

    /// The one way every file gets in: Add Files, a drop, Open With and the pickers all come here (D-531, D-546).
    /// Folders are walked off the main thread; hidden files, packages, links and discs inside a folder are named, not added; more than 100
    /// files asks first; the rest is delivered, and one quiet line names what was skipped. `deliver` runs on the main thread, once, with the
    /// files to add (empty when none, or when the person said no).
    /// - Parameters: urls what was chosen or dropped; target the tab that takes them; deliver what to do with the files.
    private func intake(_ urls: [URL], target: WorkflowTab, deliver: @escaping ([URL]) -> Void) {
        // The tab's types and wording, and whether any file named directly is kept (Properties reads any file).
        let rules = intakeRules(for: target)
        let anyDirect = target == .properties
        // A new drop replaces the old note, and no second add starts while this one is read.
        droppedNote = nil
        pendingIntakes += 1
        loadingDrop = true
        // The disk is read away from the main thread, so a big folder never freezes the window.
        DispatchQueue.global(qos: .userInitiated).async {
            // Sort everything; the disc check is the same one the drop uses (D-484).
            let scan = DroppedFiles.scan(urls, accepts: { rules.types.contains($0.pathExtension.lowercased()) },
                                         isDisc: { DiscRules.classify(url: $0) != nil }, anyDirectFile: anyDirect)
            // Back on the main thread to use the answer.
            DispatchQueue.main.async {
                // This read is over; adding is allowed again when no other read is going.
                self.pendingIntakes -= 1
                if self.pendingIntakes <= 0 { self.pendingIntakes = 0; self.loadingDrop = false }
                // A big folder asks first.
                var files = scan.files
                var declined = false
                if DroppedFiles.needsAsk(files.count) {
                    // The only pop-up in this path: adding hundreds of files is a decision, not an accident.
                    let alert = NSAlert()
                    alert.messageText = DroppedFiles.question(files.count)
                    alert.informativeText = "Each file is read before it can be used, which can take a while."
                    alert.addButton(withTitle: "Add All \(files.count)")
                    alert.addButton(withTitle: "Cancel")
                    if alert.runModal() != .alertFirstButtonReturn { files = []; declined = true }
                }
                // The one quiet line: what was skipped, or why nothing was added.
                var line = DroppedFiles.note(scan.skipped, accepted: rules.word)
                if files.isEmpty && !declined && scan.skipped.isEmpty && !urls.isEmpty {
                    line = "No \(rules.word) files were found."
                } else if files.isEmpty && !declined, let found = line {
                    line = "Nothing was added. " + found
                }
                self.showDroppedNote(line)
                deliver(files)
            }
        }
    }

    /// Show the quiet line under the tabs, and clear it after a while or when the next add starts (D-546).
    /// Nil clears it. A later line replaces an earlier one, and the clearing timer only clears the line it was started for.
    func showDroppedNote(_ text: String?) {
        // New text (or none).
        droppedNote = text
        // Count this showing so an old timer cannot clear a newer line.
        droppedNoteShowing += 1
        let mine = droppedNoteShowing
        // Quiet: it goes away by itself.
        guard text != nil else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) {
            if self.droppedNoteShowing == mine { self.droppedNote = nil }
        }
    }

    /// Stage picker selections for inspection before allowing them into the queue.
    /// Entry point for the Add Files button and menu.
    func addFiles() {
        // Ignore while a drop is still being read, so the same files cannot be added twice.
        guard !loadingDrop else { return }
        // Choose files or folders; the shared intake sorts them, then enqueue inspects them before they join the list.
        let chosen = pickMedia(multiple: true, types: MediaTypes.all)
        // Nothing chosen.
        guard !chosen.isEmpty else { return }
        // A single disc folder or image chosen here opens the disc sheet, as a drop does (D-484).
        if chosen.count == 1, DiscRules.classify(url: chosen[0]) != nil { openDisc(chosen[0]); return }
        // Everything else is sorted and added.
        intake(chosen, target: .remuxing) { files in self.enqueue(files) }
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
            // Sort the positions and read the URLs back in drop order.
            let dropped = files.keys.sorted().compactMap { files[$0] }
            // One disc image or disc folder opens the Save from a Disc sheet; such a drop did nothing before. The disc check comes first (D-484).
            // The Properties tab still reads a dropped file's report, so a disc dropped there is not taken.
            // Allow new drops again, open the sheet, and show any waiting file.
            if target != .properties, dropped.count == 1, DiscRules.classify(url: dropped[0]) != nil { self.loadingDrop = false; self.openDisc(dropped[0]); self.showPendingFileSoon(); return }
            // Folders are walked, other items sorted, and the skipped named, by the one shared path (D-531, D-546).
            self.intake(dropped, target: target) { files in
                // On every exit path, show any file that was waiting to be shown.
                defer { self.showPendingFileSoon() }
                // Route to the tab that was in view when the drop happened.
                if target == .properties {
                    // No file arrived.
                    guard let source = files.first else {
                        // Tell the person (unless the quiet line already says why).
                        if self.droppedNote == nil { self.propertiesStatus = "Could not read the dropped file." }
                        return
                    }
                    // One file at a time; a folder holding several is refused.
                    guard files.count == 1 else { self.propertiesStatus = "Drop one file at a time."; return }
                    // Forget any file queued earlier so this one wins.
                    self.pendingProperties = nil
                    // Read its properties.
                    self.inspectProperties(source)
                // Metadata tab route.
                } else if target == .metadata {
                    // State may have changed while loading; check again.
                    guard !self.metadataLocked, !self.inspecting, !self.joining, !self.metadataDraft.editing else { return }
                    // One supported media file is needed.
                    guard files.count <= 1 else { self.metadataStatus = "Drop one media file at a time."; return }
                    guard let source = files.first, self.isSupportedMedia(source) else {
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
                    self.appendJoinClips(files)
                } else {
                    // Remux tab: add and inspect the files; fromDrop true marks how they arrived.
                    self.enqueue(files, fromDrop: true)
                }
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
        // Folders are walked and the skipped named, by the one shared path; Open With takes video and sound of any kind (D-531, D-546).
        intake(urls, target: .remuxing) { files in self.routeOpened(files) }
    }

    /// Sends the files that Open With or the Dock brought in to the tab that suits them.
    private func routeOpened(_ files: [URL]) {
        // Nothing usable; the quiet line says why.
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
        // Files already in the list are not added twice; say so, so nothing is dropped silently (D-546).
        let already = supported.count - added.count
        if already > 0 {
            // One quiet sentence, added to whatever the intake said.
            let text = already == 1 ? "1 file is already in the list." : "\(already) files are already in the list."
            showDroppedNote([droppedNote, text].compactMap { $0 }.joined(separator: " "))
        }
        // Nothing new: stop.
        guard !added.isEmpty else { return }
        // Starting a fresh batch. The person's Batch Defaults choices are kept, so they survive queueing (D-525); only an audio
        // format is not carried to new files, and the two choices that move or replace originals always start from Settings.
        if sources.isEmpty && pendingJobs.isEmpty && activeJob == nil {
            // An audio format chosen earlier is not carried to new files.
            // Every untouched choice follows the current Settings; only what the person changed is laid over them (D-518). None
            // of this is remembered.
            let defaults = OptionDefaults.live
            setOptionsQuietly { chosen in
                if chosen.isAudio { chosen.format = QueueOptions().format }
                chosen.refreshFromSettings()
                // Trash-the-source, and replace-same-format-sources (off unless Settings turns it on, D-519).
                chosen.trashSourceAfterExport = defaults.trashSource
                chosen.overwrite = defaults.replaceSameFormat
            }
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

    /// Read one failed file again (the row's Try Again button, D-520). Other files are not touched.
    func retryInspection(of source: URL) {
        // One reading round at a time, and only for a file that is listed and failed.
        guard !inspecting, sources.contains(source), inspectionFailures.contains(source) else { return }
        inspect([source])
    }

    /// True while this file waits to be read or is being read; its row cannot be used yet (D-526).
    func isReading(_ source: URL) -> Bool { unreadFiles.contains(source) }

    /// True when a row is not finished: still to be read, or read but its format is not settled while others are read (D-526).
    /// Such a row stays locked while others are read; a finished row can be used at once.
    func isUnsettled(_ source: URL) -> Bool {
        // Nothing is unsettled when no reading is going on.
        guard inspecting else { return false }
        // Not read yet, or read and still blocked: the format check at the end of the round may still move it to a usable format.
        return unreadFiles.contains(source) || inspections[source].map { $0.blocker(for: effectiveOptions(for: source)) != nil } ?? true
    }

    /// How ready one listed file is, with its reason and fix (FileReadiness, D-520).
    func readiness(of source: URL) -> FileReadiness {
        // What the worker found, if the file has been read.
        let info = inspections[source]
        // The options this file will really use.
        let chosen = effectiveOptions(for: source)
        // Why the chosen format cannot be made, if it cannot.
        let blocker = info?.blocker(for: chosen)
        // Would MKV remove the blocker?
        var asMKV = chosen
        asMKV.format = "MKV"
        let mkvWorks = info.map { $0.formatErrors["MKV"] != nil && $0.blocker(for: asMKV) == nil } ?? false
        // A failed read keeps its reason; a file with no facts and no failure is still to be read.
        let failed = inspectionFailures.contains(source)
        return FileReadiness.judge(failureReason: failed ? (failureReasons[source] ?? "The file could not be read.") : nil,
                                   isReading: !failed && (info == nil || isUnsettled(source)),
                                   blocker: blocker, trimProblem: info == nil ? nil : trimBlocker(source),
                                   mkvWouldWork: mkvWorks, formatIsMKV: chosen.format == "MKV")
    }

    /// Does what a row's fix button says, for that one file (D-520).
    func applyFix(_ fix: ReadinessFix, to source: URL) {
        switch fix {
        case .useMKV:
            // Only this file's own format changes; every other option follows Batch Defaults.
            var chosen = effectiveOptions(for: source)
            chosen.format = "MKV"
            saveOptions(chosen, for: source)
        case .tryAgain:
            retryInspection(of: source)
        }
    }

    /// Ends the reading of files: the worker this app started for the file being read is ended by its handle, and the files not
    /// yet read are left unread with a Try Again button (D-526). Nothing else on the Mac is stopped.
    func stopReading() {
        // Only while files are being read.
        guard inspecting, !stoppingReading else { return }
        stoppingReading = true
        // End the one worker this app started (not any other program); the engine ends its own helper tools on this signal.
        if let worker = readingWorker, worker.isRunning { worker.terminate() }
    }

    /// Records one file's result the moment it is read, so its row is usable while the others are still read (D-526).
    /// Parameters: result the facts, or nil on failure; failure the short reason for the row and the full text for the Run Log.
    private func publishRead(_ url: URL, result: QueueInspection?, failure: (reason: String, log: String)?) {
        // The file may have been removed while it was read.
        defer { unreadFiles.remove(url) }
        guard sources.contains(url) else { return }
        if let result {
            // The facts replace any older ones for this file, and an earlier failure is forgotten.
            inspections[url] = result
            failureReasons[url] = nil
        } else if let failure {
            // Mark the file failed so its row shows the reason and Try Again.
            if !inspectionFailures.contains(url) { inspectionFailures.append(url) }
            failureReasons[url] = failure.reason
            transcript.append(failure.log)
        }
    }

    /// Probe source files off the main actor and retain diagnostics for unrecognized files.
    /// Runs the worker once per file (`--queue-inspect`) on a background thread and publishes each file as soon as it is read
    /// (D-526): its facts or its failure reason, with 'Reading X (3 of 20)' shown meanwhile. Sets `inspecting` while it works; never throws.
    private func inspect(_ files: [URL]) {
        // No worker script in the app bundle: record the failure for every file instead of crashing.
        guard let script = engine else {
            // Only add files not already listed as failed.
            inspectionFailures.append(contentsOf: files.filter { !inspectionFailures.contains($0) })
            for url in files { failureReasons[url] = "The app bundle is missing its remux engine." }
            // Message for the person.
            status = "The app bundle is missing its remux engine."
            // Put a formatted diagnostic in the log.
            transcript.append(WorkerDiagnostics.record("Inspecting files", reason: status) + "\n")
            return
        }
        // Disables Add Files and similar while the work runs.
        inspecting = true
        // A fresh round: nothing has been asked to stop.
        stoppingReading = false
        // Every file of this round is still to be read.
        unreadFiles.formUnion(files)
        // Files being retried are no longer failed until proven otherwise.
        inspectionFailures.removeAll { files.contains($0) }
        for url in files { failureReasons[url] = nil }
        // Start asynchronous work on the main actor; awaits below do not block the interface.
        Task {
            // Check that the helper tools (ffmpeg and others) exist; skipped when a job runs, because tools were checked to start it.
            if !running, !(await checkTools(script)) {
                // If setup did not finish, all these files count as failed so Retry is offered.
                inspectionFailures.append(contentsOf: files)
                for url in files { failureReasons[url] = "Tool setup did not complete." }
                unreadFiles.subtract(files)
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
            // Run the whole loop on a background thread; each result is handed to the main actor the moment it is ready.
            let model = self
            await Task.detached {
                // One worker process per file, one after another, so the load stays low.
                for (number, url) in files.enumerated() {
                    // Stop Reading was pressed: the files not yet read are left unread, each with a reason and Try Again.
                    if await MainActor.run(body: { model.stoppingReading }) {
                        await MainActor.run { model.publishRead(url, result: nil, failure: (
                            reason: "Reading was stopped before this file was read.", log: "Reading stopped: \(url.lastPathComponent) was not read.\n")) }
                        continue
                    }
                    // Say which file is being read, so a long read does not look frozen. An MKV may get the second-eye check,
                    // which can take up to 5 minutes for a cloud or network file (#486 item 5, D-298).
                    let note = SecondEyeNotice.queueStatus(name: url.lastPathComponent, number: number + 1, of: files.count)
                    await MainActor.run { model.readingNote = note; if !model.running { model.status = note } }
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
                    // This file's result: facts, or a failure with its short reason and its full log text.
                    var found: QueueInspection?
                    var failure: (reason: String, log: String)?
                    // do-catch handles a launch failure (for example the program cannot be started).
                    do {
                        // Start the process.
                        try worker.run()
                        // Hand the handle to the main actor, so Stop Reading can end exactly this worker.
                        await MainActor.run { model.readingWorker = worker }
                        // Close our copy of the write end so reading sees end-of-file when the worker exits; without this the read below would never finish.
                        try? pipe.fileHandleForWriting.close()
                        // Read all output to the end.
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        // Wait for the exit status.
                        worker.waitUntilExit()
                        await MainActor.run { model.readingWorker = nil }
                        // True when Stop Reading ended this worker.
                        let stopped = await MainActor.run { model.stoppingReading }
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
                            found = result
                        } else if stopped {
                            // Ended on request: not a fault of the file.
                            failure = (reason: "Reading was stopped before this file was finished.", log: "Reading stopped: \(url.lastPathComponent) was not finished.\n")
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
                            failure = (reason: FileReadiness.failureReason(reason, output: detail),
                                       log: "Could not inspect \(url.lastPathComponent):\n" + (detail.isEmpty ? diagnostic : "\(diagnostic)\n\(detail)") + "\n")
                        }
                    // The launch itself threw.
                    } catch {
                        // Record the launch problem.
                        let diagnostic = WorkerDiagnostics.record("Launching inspection for \(url.lastPathComponent)",
                                                                  // converts the thrown error to text.
                                                                  reason: WorkerDiagnostics.reason(error))
                        // Remember it.
                        failure = (reason: WorkerDiagnostics.reason(error), log: "Could not inspect \(url.lastPathComponent):\n\(diagnostic)\n")
                    }
                    // Publish this file now, so its row is ready while the others are still read (D-526).
                    let foundNow = found, failureNow = failure
                    await MainActor.run { model.publishRead(url, result: foundNow, failure: failureNow) }
                }
            // Wait for the detached task.
            }.value
            // Look for Auro-3D immersive audio, only in sources that still are listed and have lossless sound.
            detectAuro(files.filter { hasLosslessAudio($0) && sources.contains($0) })
            // Move files the current format cannot hold to a usable one.
            chooseUsableFormats(for: files)
            // The round is over.
            unreadFiles.subtract(files)
            readingNote = nil
            stoppingReading = false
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
        // Keep everything the list holds so Undo can bring it back (D-534). This comes first so the chapter picture folders below stay.
        keepListForUndo()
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
        automaticFormats.removeAll()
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
        failureReasons.removeAll()
        // Do not overwrite a running job's status.
        if !running {
            // Say what to do next.
            status = pendingJobs.isEmpty ? "Add video or audio files to begin." : "Queue ready."
        }
    }

    /// Remove one staged file without discarding options for other files.
    /// Refused only for a file that is still being read (D-526): a finished file can be removed while others are read. Updates the status line to match what is left.
    /// Select one Input Files row, or none (nil).
    func selectSource(_ source: URL?) { selectedSource = source }

    /// Move the selection up (-1) or down (1) the Input Files list; with nothing selected, Down picks the first and Up the last (D-533).
    func moveSelection(by step: Int) {
        // Nothing to select.
        guard !sources.isEmpty else { return }
        // Where the selection is now, if it is still listed.
        let current = selectedSource.flatMap { sources.firstIndex(of: $0) }
        // The new place, kept inside the list.
        let next = current.map { min(max($0 + step, 0), sources.count - 1) } ?? (step > 0 ? 0 : sources.count - 1)
        selectedSource = sources[next]
        // The keyboard moved it, so that row takes the focus.
        keyboardFocusRow = sources[next]
    }

    /// Remove the selected row (the Delete key). Does nothing while a text field is being edited, so Delete never removes a row
    /// while someone is correcting an output name (D-533). The selection moves to the neighbouring row.
    func removeSelectedSource() {
        // A field being edited keeps its own Delete key.
        if NSApp.keyWindow?.firstResponder is NSText { return }
        // Only a listed row.
        guard let source = selectedSource, let index = sources.firstIndex(of: source), !isUnsettled(source) else { return }
        // Remove it, like the row's own button.
        removeSource(source)
        // Select the row that took its place (or the new last one), if any remain.
        if !sources.isEmpty {
            let next = sources[min(index, sources.count - 1)]
            selectedSource = next
            keyboardFocusRow = next
        }
    }

    /// Open the per-file options sheet for one file; the same action as its Edit Options… button. Needs the file read first.
    func openEditor(for source: URL) {
        // The sheet needs the file's tracks.
        guard inspections[source] != nil else { return }
        // Start the draft from this file's own overrides if it has any, else from the batch options.
        draft = effectiveOptions(for: source)
        // Showing the sheet is driven by setting editor to a selection for this file.
        editor = QueueEditorSelection(source: source)
    }

    /// Command-I: show the Properties of the selected row. True when there is a selected row still in the list and no options sheet open.
    var canShowPropertiesOfSelectedSource: Bool {
        // A listed row, and no options sheet open over the window.
        guard let source = selectedSource, sources.contains(source) else { return false }
        return editor == nil
    }

    func removeSource(_ source: URL) {
        // Wait until this file's own result has arrived.
        guard !isUnsettled(source) else { return }
        // Keep the row's state so Undo can bring it back (D-534); before the removal, which lets go of its chapter pictures.
        if let memory = undoMemory(of: source) { keepForUndo(UndoStep(kind: .removeFile, files: [memory])) }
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
        // A removed row cannot stay selected.
        if let chosen = selectedSource, removed.contains(chosen) { selectedSource = nil }
        // Withdraw them from other tabs' hand-offs (pending Properties and Metadata).
        withdraw(removed)
        // Forget their failures.
        inspectionFailures.removeAll { removed.contains($0) }
        for source in removed { failureReasons[source] = nil }
        // Drop per-file state for each removed file.
        for source in removed {
            // Facts.
            inspections.removeValue(forKey: source)
            // Own sheet.
            overrides.removeValue(forKey: source)
            automaticFormats.removeValue(forKey: source)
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

    // MARK: Undo for Clear, Remove and removing a waiting job (D-534)

    /// What this window knows about one listed row, or nil when it is still being read (it has no facts to bring back yet).
    fileprivate func undoMemory(of source: URL) -> UndoFile? {
        let failed = inspectionFailures.contains(source)
        // A row with neither facts nor a failure is still being read: there is nothing to restore.
        guard inspections[source] != nil || failed else { return nil }
        var memory = UndoFile(source: source, stamp: FileStamp.read(source))
        memory.facts = inspections[source]
        memory.override = overrides[source]
        memory.automaticFormat = automaticFormats[source]
        memory.alac = alacOverrides[source]
        memory.customName = customNames[source]
        // The typed text and the unit it was typed in, together.
        if let range = remuxRanges[source] { memory.trim = TrimMemory(start: range.start, end: range.end, method: range.method, unit: joinUnit) }
        memory.chapters = editedChapters[source]
        memory.pictureChoice = chapterPictureChoice[source]
        memory.blank = blankMemories[source]
        memory.auro = auroDetection[source]
        memory.auroUnchecked = auroUnchecked.contains(source)
        memory.failed = failed
        memory.failureReason = failureReasons[source]
        return memory
    }

    /// Keep one step for Undo; a step pushed out of the bounded list lets go of what it held.
    fileprivate func keepForUndo(_ step: UndoStep) {
        for dropped in listUndo.push(step) { releaseUndoStep(dropped) }
    }

    /// Keep the whole Input Files list for Undo (Clear Input Files). Nothing is kept when no row has finished being read.
    fileprivate func keepListForUndo() {
        let memories = sources.compactMap { undoMemory(of: $0) }
        if !memories.isEmpty { keepForUndo(UndoStep(kind: .clear, files: memories)) }
    }

    /// Let go of the chapter pictures a step held, unless an edit, a job or another step still uses them.
    private func releaseUndoStep(_ step: UndoStep) {
        for file in step.files { releaseChapterFolder(of: file.chapters) }
        releaseChapterFolder(at: step.job?.job.pictureFolder)
    }

    /// Let every step go, at quit (D-534): nothing can be undone after the app has closed.
    func releaseUndoSteps() {
        for step in listUndo.removeAll() { releaseUndoStep(step) }
    }

    /// True when a list step can be brought back (the Undo menu item reads this).
    var listCanUndo: Bool { listUndo.canUndo }
    /// The Edit menu's title for the step Undo would take: "Undo Clear Input Files", or plain "Undo".
    var undoMenuTitle: String { listUndo.newest.map { "Undo \($0.title)" } ?? "Undo" }

    /// True when a window or sheet is open over the lists, so a restore would change them under it.
    private var anySheetOpen: Bool {
        editor != nil || trimming != nil || trimmingRemux != nil || chapterTarget != nil || blackBarsShowing || discOpening != nil
            || metadataDraft.editing || catalogAsk.question != nil || layoutSession != nil
    }

    /// Command-Z outside the chapter editor: bring back the newest step. Says in one line why when it cannot (D-534).
    func undoList() {
        guard let step = listUndo.newest else { return }
        let situation = ListUndoRules.Situation(sheetOpen: anySheetOpen, queueLocked: !canChangeWaitingJobs)
        if let why = ListUndoRules.refusal(for: step.kind, situation) { showDroppedNote(why); return }
        switch step.kind {
        case .clear, .removeFile: restoreFiles(step)
        case .removeJob: restoreJob(step)
        }
    }

    /// Put removed rows back, merging with what is listed now: a file added again since keeps its newer entry, a file that is gone or
    /// changed stays out, and a typed output name another file now uses is not given back. The reasons go in one line.
    private func restoreFiles(_ step: UndoStep) {
        // A row whose trim was typed in the other unit (Time/Frame) cannot come back with its trim, and without it the whole file
        // would be remuxed, with trash or replace applying. Like Edit on a waiting job, Undo refuses and keeps the step.
        for memory in step.files where memory.trim != nil {
            if ListUndoRules.trim(memory.trim, currentUnit: joinUnit, typedSections: typedTrimSections) == .leaveOut {
                showDroppedNote("\(memory.source.lastPathComponent) cannot come back: its trim was typed in the other unit (Time/Frame). Change the unit back, then press Undo.")
                return
            }
        }
        _ = listUndo.pop()
        var notes: [String] = []
        var back = 0
        for memory in step.files {
            let name = memory.source.lastPathComponent
            let verdict = ListUndoRules.judge(name: name, then: memory.stamp, now: FileStamp.read(memory.source), alreadyListed: sources.contains(memory.source))
            if case .skip(let why) = verdict { notes.append(why); continue }
            let source = memory.source
            sources.append(source)
            if let facts = memory.facts { inspections[source] = facts }
            overrides[source] = memory.override
            automaticFormats[source] = memory.automaticFormat
            alacOverrides[source] = memory.alac
            // The typed name comes back only when no other file or waiting job has taken it since.
            if let typed = memory.customName {
                let others = customNames.values.map { $0 } + pendingJobs.map { ($0.outputName as NSString).deletingPathExtension }
                if ListUndoRules.nameMayReturn(typed, takenBy: others) { customNames[source] = typed }
                else { notes.append("\(name) came back without the name \(typed), which is used now.") }
            }
            // The trim is read in the unit it was typed in, as a stopped job's is (TrimUnitSwitch).
            switch ListUndoRules.trim(memory.trim, currentUnit: joinUnit, typedSections: typedTrimSections) {
            case .noSection: break
            case .putBack: if let trim = memory.trim { remuxRanges[source] = ClipRange(start: trim.start, end: trim.end, method: trim.method) }
            case .putBackInJobUnit:
                if let trim = memory.trim { joinUnit = trim.unit; remuxRanges[source] = ClipRange(start: trim.start, end: trim.end, method: trim.method) }
            case .leaveOut: notes.append("The trim of \(name) was typed in the other unit (Time/Frame), so it was left out.")
            }
            editedChapters[source] = memory.chapters
            chapterPictureChoice[source] = memory.pictureChoice
            blankMemories[source] = memory.blank
            auroDetection[source] = memory.auro
            if memory.auroUnchecked { auroUnchecked.insert(source) }
            // A file with lossless sound is checked for Auro-3D again if no result came back with it, as in `restore(_:)`.
            if auroDetection[source] == nil && hasLosslessAudio(source) { detectAuro([source]) }
            if memory.failed {
                inspectionFailures.append(source)
                failureReasons[source] = memory.failureReason
            }
            back += 1
        }
        // Pictures of rows that stayed out are let go; those of the rows that came back are now an edit's and stay.
        for memory in step.files { releaseChapterFolder(of: memory.chapters) }
        showDroppedNote(ListUndoRules.summary(title: step.title, restored: back, notes: notes))
        if !running { status = inspectionFailures.isEmpty ? "Ready to add to queue." : "Could not inspect \(inspectionFailures.count) \(inspectionFailures.count == 1 ? "file" : "files")." }
    }

    /// Put a removed waiting job back at its place, with the same checks a failed job gets when put back: its files may not clash with
    /// another job, its output name must still be free, and an input must not have changed since the job was added.
    private func restoreJob(_ step: UndoStep) {
        guard let memory = step.job else { _ = listUndo.pop(); return }
        let job = memory.job
        // An input that changed since the job was added would be refused when the job runs: say so now, and let the step go.
        if let added = memory.added, job.inputs.map({ FileFacts.live.saved($0.path) }) != added {
            _ = listUndo.pop()
            releaseUndoStep(step)
            showDroppedNote("\(job.name) was not brought back: a file it reads has changed since it was removed.")
            return
        }
        // Clashes that may pass (another job removed, a name freed) keep the step, so Undo can be pressed again.
        // The job and the jobs that went with it come back together, each checked against the jobs that are waiting now.
        let together = [memory] + memory.companions
        let others = pendingJobs + (activeJob.map { [$0] } ?? [])
        for each in together {
            switch PutBack.decide(files: each.job.files, destinationKey: each.destinationKey, existing: others.map(\.files), reservedKeys: reservedDestinations) {
            case .clash(let file):
                showDroppedNote(QueueJobRules.clashMessage(file))
                return
            case .nameTaken:
                showDroppedNote("Another waiting job already saves under the name \(each.job.outputName), so \(job.name) was not brought back yet.")
                return
            case .allowed: break
            }
            if let words = claimRefusal(claimWants(each.job)) { showDroppedNote(words); return }
        }
        _ = listUndo.pop()
        // In their old order, so each lands at the place it had.
        for each in together.sorted(by: { $0.index < $1.index }) {
            reservedDestinations.insert(each.destinationKey)
            addedFacts[each.job.id] = each.added
            pendingJobs.insert(each.job, at: min(each.index, pendingJobs.count))
        }
        if queueRunning { updateQueueProgress() }
        showDroppedNote(ListUndoRules.summary(title: step.title, restored: 1, notes: []))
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
        // The worker claims each file as it reaches it; claiming a whole library here would hold one open file for each (D-596).
        case .layoutFix: return []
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
    func removePendingJob(_ id: UUID, undoable: Bool = false) {
        // Nothing that needs the worker to be idle may be changed under it.
        guard canChangeWaitingJobs else { return }
        // Find the job; ignore if gone.
        guard var index = pendingJobs.firstIndex(where: { $0.id == id }) else { return }
        // The person's own removal can be undone (D-534); taking a job back to its tab to edit it cannot, as it comes back from there.
        if undoable {
            let job = pendingJobs[index]
            var memory = UndoJob(job: job, index: index, destinationKey: job.destinationKey, added: addedFacts[job.id])
            // The IAMF copy of a remux goes and comes back with it: it reads the file the remux may trash, so alone it would
            // always clash on Undo. Places are noted before anything is removed.
            if job.jobKind != .iamfCopy {
                for (place, other) in pendingJobs.enumerated() where other.jobKind == .iamfCopy && other.source == job.source {
                    memory.companions.append(UndoJob(job: other, index: place, destinationKey: other.destinationKey, added: addedFacts[other.id]))
                }
            }
            keepForUndo(UndoStep(kind: .removeJob, job: memory))
            for companion in memory.companions {
                reservedDestinations.remove(companion.destinationKey)
                pendingJobs.removeAll { $0.id == companion.job.id }
            }
            // The list moved up where the copies stood.
            guard let moved = pendingJobs.firstIndex(where: { $0.id == id }) else { return }
            index = moved
        }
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
    var canChangeWaitingJobs: Bool { !running || queueRunning }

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

    /// Drag and drop: moves a waiting job to the place of another waiting job, by the same legal single steps as the Up and Down buttons
    /// (D-527). If the way is blocked (a job that moves a file may not pass a job that needs it) it goes as far as it legally can.
    func movePendingJob(_ id: UUID, onto targetID: UUID) {
        guard canChangeWaitingJobs, id != targetID,
              let from = pendingJobs.firstIndex(where: { $0.id == id }), let to = pendingJobs.firstIndex(where: { $0.id == targetID }) else { return }
        // The running job stands first in the list the rules look at (D-315 point 7).
        let first = activeJob.map { [$0.files] } ?? []
        let offset = QueueJobRules.reachable(first + pendingJobs.map(\.files), from: from + first.count, to: to + first.count, running: !first.isEmpty)
        // Nothing legal: say so, change nothing.
        guard offset != 0, let changed = QueueJobRules.moved(pendingJobs, from: from, by: offset) else {
            status = "That job cannot go there: a job that moves or replaces a file may not come before a job that still needs it."
            return
        }
        pendingJobs = changed
    }

    /// Shows a finished job's saved file in Finder, or its folder when the file has moved (D-527).
    func showInFinder(_ row: FinishedJob) {
        guard let path = row.revealTarget(exists: { FileManager.default.fileExists(atPath: $0) }) else {
            status = "\(row.name) is no longer where it was saved."
            return
        }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
    }

    /// Opens a failed job's run log (D-527).
    func showLog(_ row: FinishedJob) {
        guard let path = row.logPath, FileManager.default.fileExists(atPath: path) else {
            status = "The run log of \(row.name) is no longer there."
            return
        }
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    // MARK: Fix Streaming Layout (D-596)

    /// The sheet of a Fix Streaming Layout in progress; nil while none is open.
    @Published fileprivate var layoutSession: LayoutFixSession?

    /// True when Fix Streaming Layout may be started now: a job may join the queue, nothing is being read, and no such sheet is open.
    var canFixLayout: Bool { canChangeWaitingJobs && !inspecting && !loadingDrop && layoutSession == nil && engine != nil }

    /// The Jobs menu's Fix Streaming Layout…: choose files and folders, then check them (see `fixLayout`).
    func chooseLayoutFix() {
        guard canFixLayout else { return }
        // Files and folders; a folder is walked for the files inside it.
        let chosen = pickMedia(multiple: true, types: LayoutFix.typeList)
        guard !chosen.isEmpty else { return }
        fixLayout(of: chosen)
    }

    /// Looks for the MP4, M4V, M4A and MOV files in `urls` (folders are walked off the main thread and stay on one disk), checks them with
    /// the worker a few at a time ("Checking 30 of 52…", Cancel works between and during), and shows the sheet that asks what to do.
    /// Nothing is changed here; the repair itself is a queue job (`addLayoutJob`).
    func fixLayout(of urls: [URL]) {
        guard canFixLayout, let script = engine else { return }
        let session = LayoutFixSession()
        layoutSession = session
        // The disk is read away from the main thread, so a big folder never freezes the window.
        DispatchQueue.global(qos: .userInitiated).async {
            let walked = DroppedFiles.scan(urls, accepts: LayoutFix.accepts, isDisc: { DiscRules.classify(url: $0) != nil },
                                           layout: DroppedFiles.LayoutWalk())
            DispatchQueue.main.async {
                // Cancel was pressed while the folders were read.
                guard self.layoutSession === session, !session.stop.requested else { return }
                // One entry per file, even when a file and its folder were both chosen.
                var seen = Set<String>()
                let files = walked.files.filter { seen.insert(QueueJobRules.key($0)).inserted }
                session.skippedNote = DroppedFiles.note(walked.skipped, accepted: "an MP4, M4V, M4A or MOV file")
                guard !files.isEmpty else {
                    session.phase = .message("No MP4, M4V, M4A or MOV files were found.")
                    return
                }
                session.phase = .checking(done: 0, total: files.count)
                Task {
                    var parts: [LayoutFix.Scan] = []
                    var done = 0
                    var start = 0
                    // A few files at a time, so the count moves and Cancel is quick.
                    while start < files.count {
                        let chunk = Array(files[start..<min(start + LayoutFix.batch, files.count)])
                        let token = EngineCall.newToken()
                        let reply = await EngineCall.run(script: script, arguments: ["--layout-scan"], name: "Layout scan", token: token,
                                                         withCatalogs: false, stop: session.stop, payload: LayoutFix.request(chunk))
                        // Cancelled: the sheet has already gone and nothing was changed.
                        if reply.stopped || session.stop.requested || self.layoutSession !== session { return }
                        guard reply.status == 0, let part = LayoutFix.decodeScan(reply.lines, token: token) else {
                            session.phase = .message((EngineCall.failureReason(in: reply.lines) ?? "The files could not be checked.") + " Nothing was changed.")
                            return
                        }
                        parts.append(part)
                        done += chunk.count
                        start += LayoutFix.batch
                        session.phase = .checking(done: done, total: files.count)
                    }
                    let scan = LayoutFix.merged(parts)
                    session.toFix = LayoutFix.filesToFix(scan)
                    session.folderName = LayoutFix.folderName(of: session.toFix)
                    session.phase = .ready(LayoutFix.sheet(scan))
                }
            }
        }
    }

    /// Cancel on the sheet: ends the check if it runs, and closes the sheet. Nothing was changed.
    func cancelLayout() {
        layoutSession?.stop.request()
        layoutSession = nil
    }

    /// Add to Queue or Fix Now on the sheet: adds the job, closes the sheet and, for Fix Now, starts the queue (jobs already waiting run too).
    /// A refusal is shown in the sheet in one plain sentence and nothing is added.
    func finishLayout(start: Bool) {
        guard let session = layoutSession, case .ready = session.phase else { return }
        if let words = addLayoutJob(session.toFix, folderName: session.folderName) {
            session.phase = .message(words)
            return
        }
        let count = session.toFix.count
        layoutSession = nil
        showDroppedNote("Streaming layout: \(LayoutFix.files(count)) added to the queue.")
        if start { runQueue() }
    }

    /// Adds one Fix Streaming Layout job holding all of `files` to the waiting queue (D-596). Returns nil when it was added, otherwise one
    /// plain sentence saying why not (a file open in the chapter or metadata editor, a clash with a job in the queue); nothing is added then.
    /// The worker claims each file as it reaches it, so no claim is taken here for the whole list.
    /// - Parameters: files the files to repair, in order; folderName the folder they share, for the row ("Streaming layout · 12 files in Films").
    fileprivate func addLayoutJob(_ files: [URL], folderName: String) -> String? {
        guard canChangeWaitingJobs else { return "Jobs cannot be added while a job runs from a tab. Wait for it to finish." }
        guard let first = files.first else { return "There are no files to fix." }
        // A file open in an editor would be replaced under it, so it is refused with the shared sentence.
        let open = [chapterTarget?.source, trimmingRemux?.clip.url, metadataDraft.editing ? metadataSource : nil].compactMap { $0 }
        let openKeys = Set(open.map(QueueJobRules.key))
        if let held = files.first(where: { openKeys.contains(QueueJobRules.key($0)) }) { return FileUseRules.goneWords(held) }
        let job = QueuedRemux(source: first, folder: first.deletingLastPathComponent(), destinationKey: "layoutFix:" + UUID().uuidString,
                              trashesSourceAfterExport: false, settingsSummary: LayoutFix.settingsSummary(files.count),
                              arguments: ["--fix-layout"], replacesOriginal: false, outputName: folderName, jobKind: .layoutFix,
                              savedEdits: LayoutFix.request(files), layoutFiles: files)
        // The same rule as every kind of job: no file may be read by one job and replaced by another.
        if let file = QueueJobRules.clash(new: job.files, existing: queuedFiles) { return QueueJobRules.clashMessage(file) }
        pendingJobs.append(job)
        askTimeMachineSoon(for: [job])
        if queueRunning { updateQueueProgress() }
        return nil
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
        // A layout job is only a list of files; to change the list, remove it and choose the files again (D-596).
        case .layoutFix:
            status = "The streaming layout job for \(job.name) cannot be edited. Remove it and choose the files again to change it."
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
        draft.cover = setup.cover
        draft.editing = true
        metadataDraft = draft
        metadataDocument = setup.document
        metadataStatus = "These changes are back from the queue. Save them or add them to the queue again."
        tab = .metadata
    }

    /// Back to the Joining tab. With `format` the join comes back in that Output format (D-523: a queued join held for its sound drift is put
    /// back as MKV), keeping the clips, trims and name; the job itself is never altered, the tab is set up afresh and checked again.
    /// Returns true when the join is in the tab (false when the person kept the clips already there, or the set-up is missing).
    @discardableResult
    private func editJoinJob(_ job: QueuedRemux, format: String? = nil) -> Bool {
        guard let setup = job.joinSetup else { return false }
        // The tab's own sections are replaced, so only the Remux tab's typed sections count.
        let typed = remuxRanges.values.filter { !($0.start + $0.end).trimmingCharacters(in: .whitespaces).isEmpty }.count
        let cut = setup.ranges.values.contains { !($0.start + $0.end).trimmingCharacters(in: .whitespaces).isEmpty }
        let unit = TrimUnitSwitch.restore(jobUnit: setup.unit, currentUnit: joinUnit, hasSection: cut, typedSections: typed)
        if unit == .leaveOut {
            // From "Put Back as MKV" on the Queue tab the status line is not shown, so the refusal is a window (D-632).
            tellAboutQueueAdd("The sections of this join were typed in the other unit (Time/Frame). Change the unit back, then "
                              + (format == nil ? "press Edit." : "press Put Back as MKV again."), beside: format != nil)
            return false
        }
        // Clips already there are never thrown away without asking.
        if !joinList.isEmpty {
            let alert = NSAlert()
            alert.messageText = "Replace the clips in the Joining tab?"
            alert.informativeText = "The clips now listed there are cleared and the clips of this job take their place. Your files are not changed."
            alert.addButton(withTitle: "Keep the Clips")
            alert.addButton(withTitle: "Replace Them")
            guard alert.runModal() == .alertSecondButtonReturn, !running else { return false }
        }
        removePendingJob(job.id)
        clearJoinClips()
        if unit == .putBackInJobUnit { joinUnit = setup.unit }
        joinFormat = format ?? setup.format
        joinFolder = setup.folder
        joinList = setup.clips
        joinRanges = setup.ranges
        joinAuro = setup.auro
        joinTypedName = setup.typedName
        joinSelection = setup.clips.first?.id
        joinedFile = nil
        joinedAgreed = []
        joinInformation = []
        // As when clips are added: the Auro-3D menus and checks.
        let files = setup.clips.map(\.url)
        readAuroTracks(files)
        detectAuro(files)
        // The lengths, total, kept-part band and notes come back too (review M-6).
        readClipFacts(files)
        tab = .joining
        status = format == nil ? "The join is back in the Joining tab. Add it to the queue again when it is ready."
            : "The join is back in the Joining tab as \(format?.uppercased() ?? ""). Checking it again before it is queued."
        // Put back in another format: checked and queued again at once, by the same route as a new join (nothing is queued twice,
        // because the held job is dropped by the caller). If a check cannot start now, the join waits in the tab.
        if format != nil { addJoinToQueue() }
        return true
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
    /// person watches. Join anyway puts the job at the front of the queue with exactly those figures agreed; Choose MKV puts the join back in the Joining tab as MKV and checks it again (D-523); Cancel saves nothing and
    /// leaves the job in the list (the person can remove it with the cross).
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
            // D-523: the join is put back as MKV, with its clips, trims and name, and checked again at once.
            guard !joinTabLocked, editJoinJob(review.job, format: "mkv") else {
                // A job kept from last time has no set-up to put back; the person adds the join again.
                if review.job.joinSetup == nil { status = "Nothing was saved. Add the join again with MKV as the format to keep the sound exact." }
                return
            }
            // The held job is dropped, and its output name (of the old format) is let go unless another waiting job holds it.
            stoppedReviews.removeAll { $0.id == review.id }
            if !pendingJobs.contains(where: { $0.destinationKey == review.job.destinationKey }) {
                reservedDestinations.remove(review.job.destinationKey)
            }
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
    fileprivate var engine: URL? {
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
    func showProperties(of source: URL) {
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
            // A failed job kept for Put Back needs its pictures too, or re-editing chapters after a failure could delete them.
            || failedJobShelf.jobs.contains { usesJob($0) }
            // A step Undo can still bring back keeps the pictures of the chapters and the job it holds (D-534).
            || listUndo.entries.contains { step in step.files.contains { uses($0.chapters) } || usesJob(step.job?.job) }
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
    func showChapters(of source: URL, forRemux: Bool) {
        // The chapter editor runs the worker, so it needs the script and an idle app.
        // While a queue runs, the chapters of a listed file (for the next remux) may be edited; a file's own chapters may not (D-528).
        guard let script = engine, forRemux ? editsAllowedNow : !running, !inspecting, !joining else { return }
        // A file a job of the queue uses stays as it is (D-528).
        if let words = fileUseRefusal(source, replacing: !forRemux) { sayRefusal(words); return }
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
            let format = effectiveOptions(for: source).format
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
                // A job that claimed the file since the editor opened, or a file that has gone, refuses the save and keeps the edits (D-528).
                if let words = FileUseRules.saveRefusal(file: file, jobs: self.queuedFiles + self.stoppedReviews.map(\.job.files),
                                                        exists: FileManager.default.fileExists(atPath: file.path), replacing: true) { return words }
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
        guard !metadataLocked, !inspecting, !joining, !loadingDrop else { return }
        // One file chosen; it goes through the shared intake so a wrong type is named (D-546).
        let chosen = pickMedia(multiple: false)
        guard !chosen.isEmpty else { return }
        intake(chosen, target: .metadata) { files in
            // State may have changed while the file was checked.
            guard !self.metadataLocked, !self.inspecting, !self.joining, let source = files.first else { return }
            // Load it.
            self.setMetadataSource(source)
        }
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
                metadataStatus = success ? message : FailureReason.metadataReadWords(lines: result.lines)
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
                                      : MetadataEdits.CustomEdits(file: custom, tracks: marks),
                                  cover: metadataDraft.cover.request)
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
        // The cover choice is taken now, before the draft is reset below.
        let coverChoice = metadataDraft.cover
        let changed = MetadataMarks.summary(fieldCount: custom.count, marks: marks, coverNote: CoverRules.queueNote(coverChoice))
        let metadataJob = QueuedRemux(source: source, folder: folder, destinationKey: key, trashesSourceAfterExport: false,
                                       settingsSummary: (replaceOriginal ? "Metadata · replaces the original (old file to Trash)"
                                                                         : "Metadata · tagged copy and sidecars")
                                           + (changed.isEmpty ? "" : " · " + changed),
                                       arguments: ["--metadata-edit", source.path], replacesOriginal: replaceOriginal,
                                       outputName: name, jobKind: .metadataSave,
                                       metadataSetup: MetadataSetup(document: document, fields: fields, tracks: tracks,
                                                                    trackProperties: trackProperties, custom: custom,
                                                                    marks: marks, edits: request.edits,
                                                                    protectsUnchecked: AudioSettings.protectsUnchecked,
                                                                    cover: coverChoice))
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

    /// Opens the one-window Look Up & Tag for the file shown in the Metadata tab (D-537). The older pop-up route stays beside it.
    func openLookUpWindow() {
        // Only for a shown file and a worker that exists.
        guard let script = engine, let source = metadataSource else { return }
        LookUpWindows.show(source: source, script: script)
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
    var canStop: Bool { running && !stopping && (activeJob != nil || joining || waitingForEditor) }
    /// True while the queue waits for a window of the app (an editor) to close before it starts the next job; Stop cancels the waiting.
    @Published private(set) var waitingForEditor = false

    /// Ask, then end the running remux or join. The worker removes what it had not finished.
    /// Confirms with the person first (Keep Running is the default button) and does nothing when stopping is not possible. If the job changed while the question was open it asks again about the new one.
    func stopJob() {
        // Nothing stoppable is running.
        guard canStop else { return }
        // The queue is only waiting for an editor to close: nothing runs, so Stop just ends the waiting, without a question.
        if waitingForEditor {
            stopRequested = true
            stopping = true
            status = "Stopping…"
            return
        }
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
        let isLayout = activeJob?.jobKind == .layoutFix
        alert.messageText = isJoin ? "Stop joining?" : isTags ? "Stop saving the tags?" : isDisc ? "Stop saving from the disc?"
            : isLayout ? "Stop fixing the streaming layout?" : "Stop this remux?"
        // Body: what is removed and what is kept; a stopped remux puts a waiting job back at the front and stops the queue.
        alert.informativeText = isJoin
            // Text for a join.
            ? "The unfinished joined file is removed. Your clips are not changed."
                + (queued ? " The job goes back to the front of the queue, and the queue stops." : "")
            : isTags
            ? "The unfinished copy is removed and your file is not changed. The job goes back to the front of the queue, "
                + "and the queue stops."
            : isLayout
            // Files already fixed stay fixed; the file being worked on is not changed (D-596).
            ? "Files already fixed stay fixed. The unfinished copy of the file in progress is removed and that file is not changed. "
                + "The job goes back to the front of the queue, and the queue stops."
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
        // A join check runs in its own process; Stop ends that one too.
        joinCheckStop?.request()
    }

    // MARK: The unsure-lookup question (D-305)

    /// True when the question may be shown now: one is open and no other sheet of the main window is up.
    var catalogSheetVisible: Bool {
        // A question is open, the other sheets of the main window are closed and no countdown or leftover question holds the gate.
        // (No check of the countdown/leftover gate: those only begin when no run is active, and a question is open only during a
        // run, so they can never be up together; reading the gate here would also not refresh the window when it frees.)
        catalogAsk.question != nil && chapterTarget == nil && editor == nil && trimmingRemux == nil && trimming == nil && joinReview == nil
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
        // A question cannot show over an open editor or trim window: say so, and bounce the Dock, so the queue is not waiting silently (D-528).
        if isOpen && !catalogSheetVisible {
            status = Self.editorWaitStatus
            if !NSApplication.shared.isActive { NSApplication.shared.requestUserAttention(.criticalRequest) }
        }
    }

    /// A window of the app has closed: when a question was waiting behind it, the question's own words replace "close the editor".
    private func questionGateMayHaveOpened() {
        if status == Self.editorWaitStatus, catalogSheetVisible { status = Self.questionStatus }
    }

    /// True when a window of the app that would be disturbed by this job starting is open on one of its files: a file the job
    /// moves or replaces, or (for the editor that rewrites the file itself) one it reads (D-528).
    private func editorHolds(_ job: QueuedRemux) -> Bool {
        var held = false
        if let target = chapterTarget {
            held = FileUseRules.startBlocked(job: job.files, openFiles: [target.source], replacing: target.purpose == .replaceFile)
        }
        if !held, let trim = trimmingRemux {
            held = FileUseRules.startBlocked(job: job.files, openFiles: [trim.clip.url], replacing: false)
        }
        return held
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

    /// The one place the shared Time/Frame unit changes (both tabs' pickers call it).
    /// Joining: what was typed is CONVERTED, not cleared (D-540, #452): each clip's typed Start and End become the matching frame number or
    /// time using that clip's exact picture table (TrimText.switchAll). If any clip cannot be converted the unit does not change, nothing
    /// typed is touched, and the notes under the clips' boxes say why. Remuxing: its sections are still cleared after asking first
    /// (TrimUnitSwitch), because that tab has no list-wide conversion; a Cancel leaves everything as it was.
    fileprivate func changeTrimUnit(to unit: String) {
        // A switch is already reading pictures: ignore this pick and redraw the picker with the unit still in force.
        guard !switchingTrimUnit else { objectWillChange.send(); return }
        // What the shared rule says about this pick.
        switch TrimUnitSwitch.decide(current: joinUnit, requested: unit, typedSections: typedTrimSections) {
        // Same unit again: nothing to do.
        case .nothing: return
        // Nothing typed: switch, and drop any blank leftovers.
        case .switchNow:
            remuxRanges = [:]
            joinRanges = [:]
            joinTyped = [:]
            joinUnit = unit
            return
        // Typed text: Remuxing sections ask first; Joining sections are converted below.
        case .askFirst: break
        }
        // Remuxing sections typed in the old unit cannot be converted, so they are cleared, but only after asking.
        let blank = { (text: String) in text.trimmingCharacters(in: .whitespaces).isEmpty }
        let remuxTyped = remuxRanges.values.contains { !(blank($0.start) && blank($0.end)) }
        if remuxTyped {
            // The confirmation.
            let alert = NSAlert()
            alert.messageText = TrimUnitSwitch.title
            alert.informativeText = TrimUnitSwitch.message
            alert.alertStyle = .warning
            // First button is the default, so Return switches only when the person means it: Switch is first, Cancel second.
            alert.addButton(withTitle: TrimUnitSwitch.switchButton)
            alert.addButton(withTitle: TrimUnitSwitch.cancelButton)
            // Cancel: the unit and sections stay; tell the picker to redraw with the old unit.
            guard alert.runModal() == .alertFirstButtonReturn else { objectWillChange.send(); return }
        }
        let target = TrimUnit(jobText: unit), current = TrimUnit(jobText: joinUnit)
        // Each typed Joining clip, as it was first typed (or from the boxes' text when that changed from outside).
        var typed: [UUID: TypedRange] = [:]
        for entry in joinList {
            guard let range = joinRanges[entry.id], !(blank(range.start) && blank(range.end)) else { continue }
            typed[entry.id] = TypedRange.synced(existing: joinTyped[entry.id], start: range.start, end: range.end, unit: current)
        }
        // The clips whose picture tables are needed (only where something typed is in the other unit); one read for a file used twice.
        let urls = Dictionary(uniqueKeysWithValues: joinList.map { ($0.id, $0.url) })
        let needing = typed.filter { $0.value.needsPictureTable(for: target) }.keys.compactMap { id in urls[id].map { (id, $0) } }
        // Every typed section of both tabs as it is now, so a box typed in ANY clip (or the Remux tab) while the pictures are read is noticed.
        let typedOnly = { (ranges: [UUID: ClipRange]) in ranges.filter { !(blank($0.value.start) && blank($0.value.end)) } }
        let joinSnapshot = typedOnly(joinRanges)
        let remuxSnapshot = remuxRanges.filter { !(blank($0.value.start) && blank($0.value.end)) }
        switchingTrimUnit = true
        Task {
            // Read the picture tables off the main thread, one file at a time (the same read the trim player uses).
            var byFile: [URL: ClipTimeline] = [:]
            var tables: [UUID: ClipTimeline] = [:]
            for (id, url) in needing {
                if byFile[url] == nil {
                    let helpers = HelperGroup()
                    byFile[url] = try? await Task.detached(priority: .userInitiated) { try ClipTimeline.read(url, in: helpers) }.value
                }
                if let table = byFile[url] { tables[id] = table }
            }
            switchingTrimUnit = false
            // The boxes were edited while the pictures were being read: change nothing and ask the person to pick again.
            let unchanged = typedOnly(joinRanges) == joinSnapshot
                && remuxRanges.filter({ !(blank($0.value.start) && blank($0.value.end)) }) == remuxSnapshot
            guard unchanged, TrimUnit(jobText: joinUnit) == current else {
                showDroppedNote("A Start or End box (in the Joining or Remuxing tab) changed while the pictures were being read, so nothing was switched. Pick Time or Frame again.")
                objectWillChange.send()
                return
            }
            let result = TrimText.switchAll(typed, to: target, timelines: tables)
            // Any clip that cannot be converted: nothing changes, and the notes say which box and why.
            guard !result.refused else {
                joinSwitchNotes = result.notes
                showDroppedNote("Start and End were not switched to \(target == .frames ? "Frame" : "Time"): a typed value could not be converted. The notes under the clips say why; nothing you typed was changed.")
                objectWillChange.send()
                return
            }
            // Every clip converted: the boxes show the converted text, and what was first typed is kept for switching back.
            for (id, range) in result.ranges {
                joinRanges[id]?.start = range.startText
                joinRanges[id]?.end = range.endText
            }
            joinTyped = result.ranges
            joinSwitchNotes = [:]
            // Remuxing sections were typed in the old unit; the person said Switch, so they are cleared.
            remuxRanges = [:]
            joinUnit = unit
        }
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
        automaticFormats[job.source] = job.automaticFormat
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
        // A Look Up & Tag window is writing its tagged copy (review M-3).
        if LookUpWindows.isSaving { return "a Look Up & Tag save is still running" }
        // A trim window or an options sheet for a file is open.
        if trimming != nil || trimmingRemux != nil || editor != nil { return "a window for a file is open" }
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
        let selected = effectiveOptions(for: source)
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
        let selected = effectiveOptions(for: source)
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
        let selected = effectiveOptions(for: source)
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
        let selected = effectiveOptions(for: source)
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
        let format = effectiveOptions(for: source).format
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
        LossNotice.fileWarning(format: effectiveOptions(for: source).format, items: lossItems(for: source))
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
            return items.isEmpty ? nil : (source, effectiveOptions(for: source).format, items)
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
                // The new format is an automatic switch, never a "Custom" choice (D-518).
                switchFormatAutomatically(source, to: format)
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
            let selected = effectiveOptions(for: source)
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

    /// When the setting says to ask, ask once for each file being added that could get a copy of a version inside its sound
    /// and has no choice of its own (#812). Returns the answers by file, an empty dictionary when nobody needed asking, or nil on Cancel.
    private func askTrueHDVersions(_ files: [URL]) -> [URL: [String]]? {
        var answers: [URL: [String]] = [:]
        // Set by "Use for all files being added".
        var forAll: [String]?
        guard TrueHDVersions.setting() == TrueHDVersions.ask else { return answers }
        for source in files {
            guard let info = inspections[source] else { continue }
            let selected = effectiveOptions(for: source)
            let offered = info.truehdVersionsOffered(for: selected)
            guard selected.truehdVersions == nil, !offered.isEmpty else { continue }
            if let forAll { answers[source] = forAll; continue }
            let alert = NSAlert()
            alert.messageText = "\(source.lastPathComponent) has more than one version in its sound"
            alert.informativeText = "Which should get copies? The original track is kept either way. Dolby Atmos and DTS:X objects cannot be copied."
            let boxes = (["fullest"] + offered).map { name -> NSButton in
                let box = NSButton(checkboxWithTitle: TrueHDVersions.words(name), target: nil, action: nil)
                box.identifier = NSUserInterfaceItemIdentifier(name)
                box.state = name == "fullest" ? .on : .off
                return box
            }
            let every = NSButton(checkboxWithTitle: "Use for all files being added", target: nil, action: nil)
            let stack = NSStackView(views: boxes + (files.count > 1 ? [every] : []))
            stack.orientation = .vertical
            stack.alignment = .leading
            stack.frame = NSRect(x: 0, y: 0, width: 360, height: CGFloat(stack.views.count) * 24)
            alert.accessoryView = stack
            alert.addButton(withTitle: "Add to Queue")
            alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
            guard alert.runModal() == .alertFirstButtonReturn else { return nil }
            let ticked = boxes.filter { $0.state == .on }.compactMap { $0.identifier?.rawValue }
            // Nothing ticked is read as the fullest version, the safe default.
            answers[source] = ticked.isEmpty ? ["fullest"] : ticked
            if every.state == .on { forAll = answers[source] }
        }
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
        // MP4 and MOV keep subtitles as separate files; an MKV does too when sing-along text is made for it (D-617).
        } else if !plain && chosen.includeSubtitles && (["MP4", "MOV"].contains(chosen.format)
            || (chosen.format == "MKV" && SingAlongTextSetting.isOn)) {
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
    func plannedOutputs(_ files: [URL], listing: Bool = false) -> [URL: PlannedOutput] {
        // Names taken by jobs already in the queue.
        var reserved = reservedDestinations
        // The name of a join in progress also counts.
        if let joinReservation { reserved.insert(joinReservation) }
        // Results by source file.
        var planned: [URL: PlannedOutput] = [:]
        // Files with a typed name come first, so a default name can never take a name the person asked for.
        for source in files.filter({ customNames[$0] != nil }) + files.filter({ customNames[$0] == nil }) {
            // Plan with this file's effective options; skip files without facts.
            guard let output = plannedOutput(source, options: effectiveOptions(for: source), typed: customNames[source],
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
        // Files that are finished can be queued while others are still read (D-526); an unfinished one cannot.
        guard !ready.isEmpty, !ready.contains(where: isUnsettled) else { return [] }
        // The IAMF plan shown to the person was made under the Eclipsa Audio settings of that moment. If they have changed since,
        // the plan (exact or a loss) may be wrong, so the files are checked again under the current settings and nothing is
        // queued yet: the person presses Add to Queue again, and is asked about the plan that is true now (#502).
        let staleIAMF = ready.filter { iamfSettingsAreStale(for: $0) }
        // Reading is already going on: the check is made again once it ends, so nothing is queued now.
        if !staleIAMF.isEmpty && inspecting { return [] }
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
        // Ask which TrueHD versions to copy, when the setting says to ask (#812); Cancel queues nothing.
        guard let versionChoices = askTrueHDVersions(ready) else { return [] }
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
            var selected = effectiveOptions(for: source)
            // The answer to "Ask for each file" is this file's choice from here on. It goes in before the options are judged:
            // judged first, ALAC and FLAC could be switched off although a ticked version still needs them (#812).
            if let answer = versionChoices[source] { selected.truehdVersions = TrueHDVersions.stored(answer) }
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
            let wantedLossless = selected.addALAC || selected.addFLAC
            selected = selected.effective(for: info, trimmed: trimmed)
            // A ticked version that cannot be made is said, never dropped quietly.
            if wantedLossless, !selected.addALAC, !selected.addFLAC,
               versionChoices[source]?.contains(where: { $0 != "fullest" }) == true {
                transcript.append("\(source.lastPathComponent): no lossless copy can be made of the versions you ticked in this format.\n")
            }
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
                               // The versions to copy: the answer just given, else this file's own choice or the setting (#812).
                               truehd_versions: selected.effectiveTrueHDVersions,
                               // Uncompressed sound of 24 bits or more: stored as ALAC or FLAC unless this file or the setting says keep it (D-603).
                               deep_pcm: selected.effectiveDeepPCM,
                               // How a downmix is made: this file's own choice or the setting (#793, D-630).
                               downmix_style: selected.effectiveDownmixStyle,
                               // Catalog lookup for video, or the music lookup for audio exports (#391).
                               lookup: selected.isAudio ? selected.musicLookup && CatalogChoices.musicBrainzOn(in: UserDefaults.standard) : selected.lookup, trickplay: selected.trickplay, catalog_artwork: selected.catalogArtwork,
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
                               chapterPictures: chapterPictureChoice[source] ?? ChapterPictureSettings.automatic,
                               // The DVD subtitle choice for an MP4, fixed now: this file's own, else Settings, else both (D-547, D-518).
                               dvdSubtitlesMP4: selected.effectiveDVDSubtitles)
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
                               replacesOriginal: replacesOriginal, inspection: info, override: overrides[source], automaticFormat: automaticFormats[source],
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
        let stored = effectiveOptions(for: source)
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
        let stored = effectiveOptions(for: source)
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
        // An earlier "not queued" note is out of date once the file is tried again.
        for file in ready { notQueuedReasons[file] = nil }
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
        // Choose files or folders of the joinable kinds; the shared intake sorts them and names what was skipped (D-531, D-546).
        let chosen = pickMedia(multiple: true, types: MediaTypes.joinTypes)
        guard !chosen.isEmpty else { return }
        intake(chosen, target: .joining) { files in if !self.joinTabLocked { self.appendJoinClips(files) } }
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
        // Read how long each clip plays, for the row text and the total (D-536); this never blocks the window.
        readClipFacts(added.map(\.url))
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
        // The selected clip, if any.
        if let id = joinSelection { removeJoinClip(clip: id) }
    }

    /// Remove one clip by its id (the row's own remove button, D-536). The list selection moves to a neighbour only when the removed clip was the selected one.
    /// Also forgets the clip's own range, typed text and Auro facts. Does nothing while a join runs.
    func removeJoinClip(clip id: UUID) {
        // Not mid-join; the clip must exist.
        guard !joinTabLocked, let index = joinList.firstIndex(where: { $0.id == id }) else { return }
        let wasSelected = joinSelection == id
        // Take it out.
        let removed = joinList.remove(at: index)
        // If no other clip uses the file, withdraw it from the other tabs' hand-offs.
        if !joinSources.contains(removed.url) { withdraw([removed.url]) }
        // Stop Auro-3D checks for it.
        releaseAuroChecks([removed.url])
        // Forget its start and end.
        joinRanges[removed.id] = nil
        joinTyped[removed.id] = nil
        // Forget its Auro-3D facts.
        joinAuro[removed.id] = nil
        // Select the neighbour, or nothing when the list is empty.
        if wasSelected { joinSelection = joinList.isEmpty ? nil : joinList[min(index, joinList.count - 1)].id }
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
        joinTyped = [:]
        // Forget the Auro-3D track choices.
        joinAuro = [:]
        // Forget the playing times.
        joinClipFacts = [:]
        // Nothing selected.
        joinSelection = nil
        // Stop Auro-3D checks for the removed files.
        releaseAuroChecks(removed)
    }

    /// Ask the worker how long each of these clips plays and show it on the clip rows (D-536, #699).
    /// The files show "reading the length…" until the worker answers; the answer comes back off the main thread, so the window stays usable.
    /// A file the worker cannot read, or a worker that gives no answer, shows "length unknown" and is mentioned in one line under the list.
    fileprivate func readClipFacts(_ files: [URL]) {
        // Nothing to ask, or no worker: leave the rows without a length.
        guard !files.isEmpty, let script = engine else { return }
        // Only files not yet answered are asked about (the same file added twice is asked once).
        let wanted = Array(Set(files)).filter { joinClipFacts[$0] == nil }
        // Every file asked about shows as being read.
        for file in wanted { joinClipFacts[file] = .reading }
        // Nothing new to ask.
        guard !wanted.isEmpty else { return }
        // Ask in the background; the answers are stored back on the main actor.
        Task {
            // The worker's answers by file path.
            let answers = await ClipFactsReader.read(wanted, script: script)
            // Each file gets its answer, or "unreadable" when the worker said nothing about it.
            for file in wanted {
                joinClipFacts[file] = answers[file.path] ?? .unreadable("The worker gave no answer.")
            }
        }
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
    func remuxAuroNote(_ source: URL, protects: Bool) -> String? {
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
    /// The work is in three parts (JoinChecking.swift): the frozen `JoinRequest` made here, `runJoinCheck` (asks the worker, never
    /// shows anything) and `finishJoin` (makes the job). The windows that ask the questions are this function's.
    private func checkJoin(besideQueue: Bool = false, checkOnly: Bool = false,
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
        // A new check clears an old refusal box, and remembers how to run itself again (for "Use MKV", D-523).
        joinRefusalBox = nil
        joinRerunBesideQueue = besideQueue
        joinRerun = { [weak self] in self?.checkJoin(besideQueue: besideQueue, checkOnly: checkOnly, then: proceed) }
        checkingClipsOnly = checkOnly
        // Remember the reservation key so it can be released on every exit path.
        // Hold the name so no queued job can claim the same output while this join runs.
        joinReservation = OutputNamer.reservationKey(folder: planned.folder, name: planned.plan.name)
        // Name shown in the progress area while the join runs (a check beside a queue shows none).
        if !beside && !checkOnly { joiningName = planned.plan.name }
        // Everything the check needs, copied now: later edits to the list or the tab cannot change a running check.
        let request = joinRequest(planned: planned, beside: beside)
        joinCheckLines = []
        if beside {
            // Only the Joining tab is locked, until the check ends. The running job's flags, Stop request, progress, status
            // and Run Log are not touched.
            joinChecking = true
            joinInformation = []
            JoinNotifier.shared.cancelled = false
        } else {
            // Clear any stop request left over from an earlier job so this one is not stopped at once.
            clearStop()
            // A new join: notification permission is asked lazily, the first time an alert would show (D-538).
            JoinNotifier.shared.beginJoin()
            // Mark the app busy so other actions are disabled and a second job cannot start.
            running = true
            // Mark that this particular busy job is a join (the progress view shows join-specific text).
            joining = true
            // Forget any earlier joined file so the "show in Finder" button does not point at stale output.
            joinedFile = nil
            joinedAgreed = []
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
            // The Stop button ends the check's worker through this handle.
            joinCheckStop = SeparateStop()
        }
        // The worker calls are asynchronous; run them in a Task so the main thread (and the UI) stays responsive.
        Task {
            // Make sure the Python tools (ffmpeg, mkvmerge and so on) are installed and usable; stop if setup failed.
            guard beside ? await checkToolsSeparately(script) : await checkTools(script) else {
                // stopJoin releases the reservation and the busy flags, then the Task ends with `return`.
                return stopJoin("Tool setup did not complete. See the Run Log.")
            }
            // Refuse the join if an Auro-3D choice would break protection (for example a track that cannot be examined).
            if let problem = await auroChoiceProblem(request.clips, chosen: request.auro, script: script) {
                // Put the reason in the Run Log as well as the status line.
                joinLog(problem)
                // End the join with the same text.
                return stopJoin(problem)
            }
            // Dry run phase: the worker only compares the clips and writes nothing.
            if !beside { status = "Comparing clips…" }
            // Message shown when the person leaves the review; nothing has been written at that point.
            let cancelled = Self.joinCancelledWords
            // What ends the worker that is running for this check: the Stop button's hold, or (beside a queue) one of its own that the
            // review's Cancel uses.
            let stopper = beside ? SeparateStop() : joinCheckStop
            let runner = joinWorkerRunner(script, beside: beside, stop: stopper)
            // "Check Clips" (D-535): one comparison, no questions, nothing written. A refusal opens the box; otherwise one line says how it went.
            if checkOnly {
                var answers = JoinAnswers(for: request)
                let outcome = await runJoinCheck(request, answers: &answers, runner: runner)
                let found: JoinReview
                switch outcome {
                case .refused(let refusal): return stopJoin(refusal, clips: request.clips)
                case .review(let review), .ready(let review): found = review
                }
                joinInformation = found.shown
                for line in joinInformation { joinLog(line) }
                noteStarts(found.startNotes, clips: request.clips)
                let waiting = found.pending != nil
                return stopJoin(JoinCheckSummary.line(questions: found.questions.count + (waiting ? 1 : 0), moreMayFollow: waiting))
            }
            // The review (D-522, #685): every question the check has (track pairing, speaker layouts, sound formats, details that will not be
            // kept, sound drift, starts that move to a keyframe) is asked in ONE window, with the recommended answers already chosen. The
            // driver runs the worker for the window; nothing is converted, agreed or queued without the person's answer there.
            let driver = JoinReviewDriver(request: request, runner: runner, context: JoinReviewBuilder.Context(
                setting: UserDefaults.standard.string(forKey: JoinAudioChoice.key), clipNames: request.clips.map { $0.url.lastPathComponent },
                format: request.format, overMode: request.options["mp4OverLimit"] as? String ?? "refuse",
                downmixStyle: DownmixStyle.setting()))
            let first: JoinReviewCheck
            switch await driver.begin() {
            case .refused(let refusal):
                // The drive is too full, the clips cannot be joined, or the comparison failed: say so and stop.
                return stopJoin(refusal, clips: request.clips)
            case .opened(let opened):
                first = opened
            }
            guard let review = driver.review else { return stopJoin(JoinRefusal.notCompared) }
            // Information lines from the worker plus the space message, copied into the Run Log.
            joinInformation = review.shown
            for line in joinInformation { joinLog(line) }
            // For each clip whose start cannot be exact, keep the message against the clip's id so the list row can show it,
            // and write it to the Run Log with the file name so the user knows which clip it is about.
            noteStarts(review.startNotes, clips: request.clips)
            var state = JoinReviewState(first: first)
            // A join with nothing to answer, tick or read as a block starts without a window.
            if state.needsWindow {
                // A question is about to wait for the person: say so if another app is in front (D-538).
                JoinNotifier.shared.tell(.needsAnswer, name: joiningName)
                let model = JoinReviewModel(
                    first: first, fileName: request.outputName, confirmTitle: besideQueue ? "Add to Queue" : "Join",
                    outputFormat: joinFormat.uppercased(),
                    recheck: { [weak self] chosen in await self?.recheckJoin(driver, answers: chosen, clips: request.clips) ?? .check(first) },
                    endWorker: { stopper?.request() }, stopWasPressed: { [weak self] in self?.stopRequested ?? true })
                joinReview = model
                // The person answers; Join, Use MKV, Cancel and a refusal are the only ways out, and each gives one answer once.
                let decision = await model.decision()
                joinReview = nil
                switch decision {
                case .cancel: return stopJoin(cancelled)
                // Nothing is made; Output switches to MKV, which keeps the sound exact, and the clips are checked again at once (D-523).
                case .useMKV: return stopJoin(Self.joinSwitchingWords, thenUseMKV: true)
                case .refused(let refusal): return stopJoin(refusal, clips: request.clips)
                case .join: state = model.state
                }
            }
            // Drift kept with a warning (no question): said plainly in the join box and the Run Log.
            for line in state.driftWarnings {
                // A check made beside a queue could not use the Run Log, so it is said again when the join runs.
                if beside { joinCheckLines.append(line) } else { joinInformation.append(line); joinLog(line) }
            }
            // The frozen answers: the request's options plus exactly what the window agreed to.
            guard let answers = driver.finish(state: state) else { return stopJoin("The join could not be started.") }
            // Stop if the user pressed Stop meanwhile, and make sure the options can be turned into JSON text.
            // (The Stop button belongs to the running job, so a check made beside a queue ignores it.)
            guard beside || !stopRequested,
                  // Said again when the join runs; a check made beside a queue could not use the Run Log.
                  let ready = finishJoin(request, answers: answers, notes: beside ? joinCheckLines : joinInformation) else {
                // Short failure text; nothing has been written.
                return stopJoin("The join could not be started.")
            }
            // Everything passed. The options are frozen in a job; the caller runs it now or keeps it for the queue.
            joinCheckStop = nil
            proceed(script, queuedJoin(ready))
        }
    }

    /// One check for the review window: the driver runs it, and the information lines and start notes follow the latest findings (the
    /// Run Log is written once, when the window opens).
    private func recheckJoin(_ driver: JoinReviewDriver, answers: [String: Int], clips: [JoinClip]) async -> JoinReviewDriver.Rechecked {
        let result = await driver.recheck(answers: answers)
        if case .check = result, let latest = driver.review {
            joinInformation = latest.shown
            noteStarts(latest.startNotes, clips: clips, log: false)
        }
        return result
    }

    /// The frozen request for a join: the list, the sections, the unit, the Auro-3D ticks, the format, the folder, the typed name
    /// and the options handed to the worker, all copied now.
    private func joinRequest(planned: PlannedOutput, beside: Bool) -> JoinRequest {
        // Snapshot the clip list; later edits to the list must not affect this run.
        let clips = joinList
        // Full destination path: the chosen folder plus the planned (collision-free) file name.
        let output = planned.folder.appendingPathComponent(planned.plan.name)
        // Plain source file paths in order; the worker takes them as strings, not URLs.
        let sources = clips.map(\.url)
        // Build one trim dictionary per clip (start, end, unit and optional method) in the same order as the sources.
        let trims = JoinRequest.trims(clips: clips, ranges: joinRanges, unit: joinUnit)
        // The JSON options handed to the worker. Besides sources, destination and trims it carries the per-format
        // exact-start settings and the Auro-3D bookkeeping (what the user ticked, what was detected, what could not
        // be checked, what was never examined) so the worker never treats an Auro-3D track as less protected.
        let options: [String: Any] = ["sources": sources.map(\.path), "destination": output.path, "trims": trims,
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
                                      // What to do with the finished join's uncompressed sound of 24 bits or more (D-603): the Settings choice.
                                      "deepPCM": DeepPCMChoice.setting(),
                                      // A TrueHD clip that is mixed down uses the disc's own version when that is not the worse choice (D-645).
                                      "truehdOwnVersions": true,
                                      // How far the sound of an MP4 or MOV join may drift from its pictures, in ms (D-496); older saved jobs lack it and read as 0.
                                      "mp4SoundDriftLimitMs": JoinSoundDrift.limit,
                                      // What to do when the sound would drift more than that (D-497); older saved jobs lack it and read as "refuse".
                                      "mp4OverLimit": JoinSoundDrift.overLimit]
        return JoinRequest(clips: clips, ranges: joinRanges, unit: joinUnit, auro: joinAuro, format: joinFormat,
                           folder: joinFolder, typedName: joinTypedName, outputFolder: planned.folder,
                           outputName: planned.plan.name, beside: beside, protectsUnchecked: AudioSettings.protectsUnchecked,
                           options: options)
    }

    /// The queued job for a checked join: the frozen options, the set-up to check again before it runs, and the reserved name.
    private func queuedJoin(_ ready: JoinReady) -> QueuedRemux {
        let setup = JoinSetup(clips: ready.clips, ranges: ready.ranges, unit: ready.unit, auro: ready.auro, format: ready.format,
                              folder: ready.folder, typedName: ready.typedName, notes: ready.notes,
                              protectsUnchecked: ready.protectsUnchecked)
        return QueuedRemux(source: ready.sources[0], folder: ready.outputFolder,
                           destinationKey: OutputNamer.reservationKey(folder: ready.outputFolder, name: ready.outputName),
                           trashesSourceAfterExport: false, settingsSummary: ready.summary,
                           arguments: ["--join", ready.json], agreedCount: ready.agreed, outputName: ready.outputName,
                           jobKind: .join, joinInputs: ready.sources, joinSetup: setup)
    }

    /// Keeps each clip's start note against the clip (for its row in the list) and writes it to the Run Log with the file name.
    private func noteStarts(_ notes: [(clip: Int, message: String)], clips: [JoinClip], log: Bool = true) {
        for note in notes where clips.indices.contains(note.clip) {
            joinStartNotes[clips[note.clip].id] = note.message
            if log { joinLog("\(clips[note.clip].url.lastPathComponent): \(note.message)") }
        }
    }

    /// Ends a join that was refused: shows what the check found (information lines, start notes, the reasons), then stops with
    /// the refusal's status line. The refusal's kind and its MKV offer are not used by any window yet.
    private func stopJoin(_ refusal: JoinRefusal, clips: [JoinClip]) {
        // A Stop the person pressed ends the check quietly: the worker's answer to being ended is not "the join could not be made" (review M-7).
        if joining && stopRequested {
            stopJoin("Joining stopped. Nothing was saved.")
            return
        }
        // Lines shown and logged first, as they were before the join was refused.
        if !refusal.shown.isEmpty {
            joinInformation = refusal.shown
            for line in refusal.shown { joinLog(line) }
        }
        // Said against the clips that have them; the clip numbers come from the worker, so a stray number is ignored.
        noteStarts(refusal.startNotes, clips: clips)
        // The reasons, for the Run Log.
        if !refusal.log.isEmpty { joinLog(refusal.log) }
        // The box in the Joining tab replaces the older plain alert (D-539); "Use MKV" only when the Output is not MKV already.
        let box = refusal.box(format: joinFormat)
        refusalBoxToShow = box
        // Said while another app is in front (D-538); a stop the person asked for says nothing.
        JoinNotifier.shared.cancelled = stopRequested
        JoinNotifier.shared.tell(.couldNotBeJoined, name: joiningName, reason: refusal.reason)
        stopJoin(refusal.status)
    }

    /// Ends a check that is to be repeated with Output switched to MKV (D-523): the check ends quietly, then the same check is made again.
    private func stopJoin(_ message: String, thenUseMKV: Bool) {
        stopJoin(message)
        if thenUseMKV { useMKVForJoin() }
    }

    /// Shows the refusal box and has VoiceOver read it. The tab is not switched: the person pressed the button there.
    private func showRefusalBox(_ box: JoinRefusalBox) {
        joinRefusalBox = box
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested,
                             userInfo: [.announcement: box.spoken, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }

    /// "Use MKV" in the refusal box: Output switches to MKV and the same check is made again at once, with the same clips, trims, name and
    /// follow-up, so nothing is queued twice (D-523). Does nothing while a check or join is under way or when there is nothing to repeat.
    func useMKVForJoin() {
        guard let again = joinRerun else { return }
        // A check made beside a running queue may be repeated beside it too (as canChangeWaitingJobs allows); anything else under way
        // says so in words, never silence (review S-4).
        // A re-run that was not made beside a queue stops at the first guard of the check while a queue runs, so it is refused here in words.
        guard !joinTabLocked, !running || (queueRunning && joinRerunBesideQueue) else {
            status = "The clips cannot be checked again just now. Try again when the current job has finished."
            return
        }
        joinRefusalBox = nil
        joinFormat = "mkv"
        again()
    }

    /// "Use Whole Clip" in the refusal box (D-566): the clip (counted from 1) is joined whole, with no start or end, and the clips are checked again.
    func useWholeClipForJoin(clip number: Int) {
        guard !joinTabLocked, joinList.indices.contains(number - 1) else { return }
        let id = joinList[number - 1].id
        joinRanges[id] = ClipRange()
        joinTyped[id] = nil
        rerunJoinCheck()
    }

    /// "Remove Clip" in the refusal box (D-566): the clip (counted from 1) leaves the list and the clips are checked again, unless none are left.
    func removeClipForJoin(clip number: Int) {
        guard !joinTabLocked, joinList.indices.contains(number - 1) else { return }
        removeJoinClip(clip: joinList[number - 1].id)
        if joinList.isEmpty { joinRefusalBox = nil; status = "The clip was removed. Add clips to join."; return }
        // One clip left: nothing to join, so no check or join is started (#729).
        if joinList.count < 2 { joinRefusalBox = nil; status = "The clip was removed. A join needs at least two clips. Add another clip to join."; return }
        rerunJoinCheck()
    }

    /// Checks the clips again after a fix, under the same rules as "Use MKV" (nothing is repeated while a check or join is under way).
    private func rerunJoinCheck() {
        guard let again = joinRerun else { return }
        guard !joinTabLocked, !running || (queueRunning && joinRerunBesideQueue) else {
            status = "The clips cannot be checked again just now. Try again when the current job has finished."
            return
        }
        joinRefusalBox = nil
        again()
    }

    /// "Show Details" in the refusal box: the Run Log is in the Joining tab, so it is made to follow its newest lines. A refusal found beside a
    /// running queue wrote to no Run Log (it belongs to the running job), so those lines are shown in a window.
    func showJoinRefusalDetails() {
        if queueRunning || (!joinCheckLines.isEmpty && transcript.isEmpty) {
            let alert = NSAlert()
            alert.messageText = "Why the clips could not be joined"
            alert.informativeText = joinCheckLines.joined(separator: "\n")
            alert.addButton(withTitle: "OK")
            alert.runModal()
        } else {
            tab = .joining
            followLog = true
            openRunLog(forTab: "joining")
        }
    }

    /// "Choose Folder…" in the refusal box (a full drive): the folder is chosen and the box closes. The join is not started for the person:
    /// they press Join Clips (or Check Clips) again when ready.
    func chooseFolderAfterRefusal() {
        let before = joinFolder
        chooseJoinFolder()
        if joinFolder != before {
            joinRefusalBox = nil
            status = "Folder changed. Press Check Clips or Join Clips to try again."
        }
    }

    /// "Close" in the refusal box.
    func dismissJoinRefusal() { joinRefusalBox = nil }

    /// "Check Clips" (D-535): runs the join check without joining, so problems are seen before the join is queued. A refusal opens the
    /// refusal box; otherwise one line says "Ready to join." or "Ready, with N questions." Nothing is written and no question is asked.
    func checkClips() {
        checkJoin(checkOnly: true) { _, _ in }
    }

    /// The way a join check reaches the worker. A check beside a queue keeps the worker's lines for the queued join; any other
    /// copies them to the Run Log, and a Stop ends the worker through `joinCheckStop`.
    private func joinWorkerRunner(_ script: URL, beside: Bool, stop: SeparateStop?) -> JoinWorkerRunner {
        return { [self] arguments, name in
            let result = await runSeparately(script, arguments: arguments, name: name, stop: stop)
            if beside {
                for line in result.lines where !line.hasPrefix("MEEDYA_") { joinCheckLines.append(line) }
            } else {
                copyToRunLog(result, name: name, stopped: stop?.requested ?? false)
            }
            return JoinWorkerResult(succeeded: result.succeeded, lines: result.lines)
        }
    }

    /// Copies the lines of a check run in its own process into the Run Log, as a normal run shows them, and says why it failed.
    private func copyToRunLog(_ result: (succeeded: Bool, lines: [String], ending: String, signalled: Bool), name: String, stopped: Bool) {
        // The ordinary lines, kept for the failure report (the same 60,000 / 32,000 limits a normal run uses).
        var kept = ""
        // A new worker run of the same join attempt: lines the earlier runs showed are not shown again (D-561).
        logRepeats.startRun()
        for line in result.lines {
            if line.hasPrefix("MEEDYA_LEFTOVERS=") { noteLeftovers(line); continue }
            if line.hasPrefix("MEEDYA_JOIN_WARNING=") { joinWarned = true; continue }
            if line.hasPrefix("MEEDYA_") { continue }
            kept.append(line + "\n")
            if kept.utf8.count > 60_000 { kept = String(kept.suffix(32_000)) }
            if line.hasPrefix("Run log: ") { workerLogPath = String(line.dropFirst("Run log: ".count)) }
            if FailureReason.isFinalFailureLine(line) { lastFailedLine = line }
            if !RunLogText.isWorkerVersionLine(line), logRepeats.shows(line) { appendToTranscript(line + "\n") }
        }
        guard !result.succeeded else { return }
        if stopped {
            // The person pressed Stop: not a failure.
            lastRunStopped = true
            transcript.append("Stopped by you.\n")
            return
        }
        // A worker ended by a signal never printed its own final line, so any earlier line is not its reason.
        if result.signalled { lastFailedLine = "The job failed: The helper program was ended before it finished." }
        transcript.append(WorkerDiagnostics.record("Processing \(name)", reason: result.ending, output: kept) + "\n")
    }

    /// Ends a join before anything has been written. Input: the status text to show. Always releases the name
    /// reservation, clears the stop flag and the busy flags so the app can accept new work.
    /// Stop a join before anything is written and say why.
    private func stopJoin(_ message: String) {
        // The check is over; nothing is left for Stop to end.
        joinCheckStop = nil
        checkingClipsOnly = false
        // A refusal is shown in the Joining tab's box (D-539), whichever way the check was made.
        let box = refusalBoxToShow
        refusalBoxToShow = nil
        if let box { showRefusalBox(box) }
        // A check made beside a running queue: let go of the name and the tab, and tell the person in a window, because the
        // status line and Run Log belong to the running job. A cancel needs no window.
        if joinChecking {
            joinReservation = nil
            joinChecking = false
            // A refusal has its box and a switch to MKV needs no window; only other failures are told in a window.
            if message != Self.joinCancelledWords && message != Self.joinSwitchingWords && box == nil {
                tellAboutQueueAdd(message, beside: true, detail: joinCheckLines)
            }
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

    /// The sentence while Output is switched to MKV and the clips are checked again (D-523).
    private static let joinSwitchingWords = "Switching to MKV and checking the clips again…"

    /// A line of a join check: in the Run Log, or, for a check made beside a running queue, kept for the queued join and
    /// for the window that reports a failure.
    private func joinLog(_ line: String) {
        if joinChecking { joinCheckLines.append(line) } else { transcript.append(line + "\n") }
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
    private func runSeparately(_ script: URL, arguments: [String], name: String,
                               stop: SeparateStop? = nil) async -> (succeeded: Bool, lines: [String], ending: String, signalled: Bool) {
        // A Stop pressed before the worker starts: nothing is started.
        if stop?.requested == true { return (false, [], "", false) }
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
            // The Settings, Audio choices for IAMF sound (D-309) go too, as a normal run sends them, so a check reads the same rules.
            let settings = try JSONEncoder().encode(["key": "", "pin": "", "runToken": UUID().uuidString, "jobName": name,
                                                     "iamfCoding": AudioSettings.iamfCoding,
                                                     "iamfApproximate": AudioSettings.iamfApproximateAllowed ? "1" : "0"])
            try worker.run()
            // A Stop pressed from now on ends this worker.
            stop?.attach(worker)
            try? pipe.fileHandleForWriting.close()
            try? settingsPipe.fileHandleForReading.close()
            let input = settingsPipe.fileHandleForWriting
            _ = fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)
            try input.write(contentsOf: settings + Data("\n".utf8))
            try? input.close()
        } catch {
            return (false, ["The check could not be started: \(WorkerDiagnostics.reason(error))"], "", false)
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
        stop?.detach()
        try? pipe.fileHandleForReading.close()
        return (worker.terminationStatus == 0, lines, WorkerDiagnostics.termination(worker), worker.terminationReason == .uncaughtSignal)
    }

    /// The three ways out of the sound drift box (D-497).
    private enum DriftAnswer { case joinAnyway, chooseMKV, cancel }

    /// Shows how far the sound may be from its pictures and asks whether to join anyway. Input: the drifts to agree to. Output: the answer.
    /// Return does not choose "Join anyway"; it needs a deliberate click.
    private func approveSoundDrift(_ items: [JoinSoundDrift.Item]) -> DriftAnswer {
        // A question is about to wait for the person: say so if another app is in front (D-538).
        JoinNotifier.shared.tell(.needsAnswer, name: joiningName)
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

    /// The start button (D-529). One listed file with nothing waiting runs straight away, as it always did. Otherwise each ready file is
    /// added to the queue on its own, so a question that is cancelled for one file leaves the others queued and that file in the list with
    /// the reason, and then the queue starts: jobs already waiting run too. Preconditions: `canRemuxAllNow` and a worker script.
    func remuxAllNow() {
        guard canRemuxAllNow else { return }
        // One file, nothing waiting: run it straight away.
        if RemuxAllNow.runsAlone(listed: sources.count, waiting: pendingJobs.count) { runSingleFileNow(); return }
        // A fresh Run Log for this start; the reasons below are written into it.
        transcript = ""
        var left: [String] = []
        // Set when the person cancelled the choice of an output folder: asking again for every file would be a nuisance.
        var folderRefused = false
        // How many of these files were really added to the waiting list by this start.
        var addedNow = 0
        for file in runnable {
            if folderRefused {
                notQueuedReasons[file] = "No output folder was chosen."
                left.append(file.lastPathComponent)
                continue
            }
            let waitingBefore = pendingJobs.count
            let statusBefore = status
            appendToQueue([file])
            // Nothing was added: say why, and keep the file listed.
            if pendingJobs.count > waitingBefore { addedNow += 1 }
            if pendingJobs.count == waitingBefore {
                let reason = status != statusBefore && status.contains("not queued") ? status : "A question was cancelled or the file could not be checked."
                notQueuedReasons[file] = reason
                left.append(file.lastPathComponent)
                transcript.append(RemuxAllNow.notQueuedLine(name: file.lastPathComponent, reason: reason) + "\n")
                if !useSourceFolder && outputFolder == nil { folderRefused = true }
            }
        }
        // Older waiting jobs are not started when every question was cancelled: Run Now started nothing the person asked for.
        guard addedNow > 0 else {
            status = "Nothing was queued. " + (left.isEmpty ? "" : "\(left.count == 1 ? "1 file stays" : "\(left.count) files stay") in the list with the reason.")
            return
        }
        // The queue includes any jobs that were already waiting.
        runQueue(keepingLog: true)
    }

    /// Runs the one listed ready input straight away, ahead of the waiting queue (nothing is waiting when this is used). Side effects:
    /// turns the input into jobs (prepareJobs) and starts them with no waiting jobs included.
    /// Prepare and run the single ready input independently of waiting queue jobs.
    private func runSingleFileNow() {
        // Stop silently if no worker script is found, or no job could be prepared.
        guard let script = jobEngine(),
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
    /// `keepingLog` keeps the Run Log lines already written for this start (the files that were not queued, D-529).
    func runQueue(keepingLog: Bool = false) {
        // Same guards as the start button: not busy, something waiting, and a worker script available.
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
            startRun(script, keepingLog: keepingLog)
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
        // Ask for notification permission up front so the finished notice can show (a lone join asks lazily instead, D-538).
        if aloneKind != .join { prepareNotifications() }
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
            // The plain sentence of the last failed job, for the status line of a job run on its own (b110, A1).
            var lastFailureSentence: String?
            // The refusal the last failed join job sent, shown in the Joining tab's box when the join ran on its own.
            var failedJoinRefusal: JoinRefusal?
            // Where the last finished job saved, for its closing summary.
            var savedPathForSummary: String?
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
                // The job about to start is looked at again against the open windows: one that would trash or replace a file being
                // edited waits until the window is closed, with a line saying so and one Dock bounce (D-528).
                var bounced = false
                while let upcoming = next.first ?? (includesWaiting ? pendingJobs.first : nil), editorHolds(upcoming), !stopRequested {
                    status = Self.editorWaitStatus
                    if !bounced, !NSApplication.shared.isActive { NSApplication.shared.requestUserAttention(.criticalRequest) }
                    bounced = true
                    waitingForEditor = true
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                }
                waitingForEditor = false
                // Stop pressed while waiting: nothing has started, so the run ends here with its jobs still waiting.
                if bounced && stopRequested { stopped = true; break }
                // The waiting list can have been emptied while the loop waited for a window; then there is nothing left to take.
                if next.isEmpty && pendingJobs.isEmpty { break }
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
                lastJoinRefusal = nil
                workerRunSummary = nil
                jobWarnings = []
                savedPathForSummary = nil
                // A new job is a new attempt, so its lines are not hidden because an earlier job showed them; the checks of this very join
                // (kept in the log) belong to its own attempt (D-561).
                if startedCount > 1 || !keepingLog { logRepeats.startAttempt() }
                let jobClock = Date()
                appendToTranscript(JobBanner.start(number: jobNumber, of: jobTotal, name: job.name, kind: job.kind, at: jobClock))
                // How the job ended, for the closing line.
                // A join's alerts start afresh (D-538).
                if job.jobKind == .join { JoinNotifier.shared.beginJoin() }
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
                protectUnchecked: job.protects, audio: job.frozenAudio, frozen: OlderQueue.settings(job.frozenSettings, live: Self.settingsEnvironment())) { fraction in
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
                    // A layout fix saves no new file: the note says what became of the files, and Show in Finder has nothing to open (D-596).
                    let layoutNote = job.jobKind == .layoutFix ? LayoutFix.note(layoutResultByWorker ?? LayoutFix.Result()) : nil
                    // A disc save may have become an MKV: the worker's own destination and note are what happened (D-543, D-547).
                    let discSaved = job.jobKind == .discSave ? discSavedByWorker : nil
                    let savedPath = discSaved?.path ?? job.folder.appendingPathComponent(job.outputName).path
                    savedPathForSummary = layoutNote == nil ? savedPath : nil
                    let savedName = discSaved.map { URL(fileURLWithPath: $0.path).lastPathComponent } ?? job.outputName
                    finishedJobs.append(FinishedJob(name: job.name, state: .done, note: layoutNote ?? ("Saved as " + savedName
                        + (job.jobKind == .join && joinWarned ? ". A start is not exact; see the Run Log." : "")
                        + (discSaved?.note.map { ". " + $0 } ?? "")),
                        savedPath: layoutNote == nil ? savedPath : nil, logPath: workerLogPath, agreedItems: LossNotice.agreedItems(inArguments: job.arguments)))
                    if let layoutNote { appendToTranscript(layoutNote + "\n") }
                    // The Joining tab offers its own result.
                    if aloneJoin {
                        joinedFile = job.folder.appendingPathComponent(job.outputName)
                        joinedAgreed = LossNotice.agreedItems(inArguments: job.arguments)
                    }
                    outcome = .done
                // The user stopped it.
                } else if lastRunStopped, job.jobKind == .metadataSave || job.jobKind == .lookupTag, let savedPath = savedByWorker {
                    // The save was already in place when Stop arrived: the job is done and is not put back, because running
                    // it again would fail. The queue still stops.
                    stopped = true
                    outcome = .done
                    finishedJobs.append(FinishedJob(name: job.name, state: .done,
                                                    note: "Saved as \(URL(fileURLWithPath: savedPath).lastPathComponent); Stop came after it finished.",
                                                    savedPath: savedPath, logPath: workerLogPath))
                } else if lastRunStopped {
                    // Mark the whole run as stopped.
                    stopped = true
                    outcome = .stopped
                    // Record it as stopped, with a note that nothing was saved.
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped, note: job.jobKind == .layoutFix
                        // Files already fixed stay fixed, so "nothing was saved" would be untrue (D-596).
                        ? LayoutFix.stoppedNote(layoutResultByWorker)
                        : aloneJoin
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
                    // The worker's own refusal line says it best (a hole in the sound, a format that cannot keep something).
                    let failureSentence = recheckFailure ?? (job.jobKind == .layoutFix ? LayoutFix.failureNote(layoutResultByWorker) : nil)
                        ?? lastJoinRefusal.map { FailureReason.sentence(fromLine: "The join failed: " + $0.reason) }
                        ?? FailureReason.sentence(fromLine: lastFailedLine)
                    lastFailureSentence = failureSentence
                    failedJoinRefusal = job.jobKind == .join ? lastJoinRefusal : nil
                    let failedRow = FinishedJob(name: job.name, state: .failed, note: failureSentence, logPath: workerLogPath)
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
                // The closing summary: how it ended, what was saved, why it failed and what to do next (D-561).
                appendToTranscript(runLogSummary(outcome: outcome, job: job, seconds: Date().timeIntervalSince(jobClock),
                                                 reason: outcome == .failed ? lastFailureSentence : nil, savedPath: outcome == .done ? savedPathForSummary : nil))
                // A join that ended says so while another app is in front (D-538): finished, stopped for the person to look at, or failed.
                // Nothing is said about a join the person stopped.
                if job.jobKind == .join {
                    let notifier = JoinNotifier.shared
                    notifier.cancelled = stopped || stopRequested || outcome == .stopped
                    switch outcome {
                    case .done: notifier.tell(.finished, name: job.name, savedPath: job.folder.appendingPathComponent(job.outputName).path)
                    case .stoppedForReview: notifier.tell(.needsAnswer, name: job.name)
                    case .failed: notifier.tell(.couldNotBeJoined, name: job.name, reason: lastFailureSentence ?? FailureReason.sentence(fromLine: lastFailedLine))
                    default: break
                    }
                }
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
                    : failures > 0 ? FailureReason.statusLine(what: "Joining", sentence: lastFailureSentence ?? FailureReason.fallback)
                    : joinWarned ? "Joined \(format) is ready, but a start is not exact. See the Run Log."
                    : "Joined \(format) is ready."
                // A join that failed with the worker's own refusal gets the same box a refused check gets, with Use MKV where it helps
                // (b110, A1; D-539, D-523).
                if failures > 0, !stopped { openRunLog(forTab: "joining") }
                if failures > 0, !stopped, let refusal = failedJoinRefusal {
                    showRefusalBox(refusal.box(format: joinFormat))
                }
            // A single job that was stopped.
            } else if stopped {
                // Reassure the user: nothing was saved.
                status = "Remux stopped. Nothing was saved."
            // A single job that was not stopped: choose between review, failure or success text.
            } else {
                // Review text explains where the file went and how to run it again.
                status = reviews > 0 ? "Remux stopped for details to review. Nothing was saved. The file has left the list: "
                    + "use Stopped for review to run it again, or add it again to choose another format."
                    : failures > 0 ? FailureReason.statusLine(what: "Remux", sentence: lastFailureSentence ?? FailureReason.fallback) : "Remux finished."
            }
            // Stopped: reset the progress bar.
            if stopped { progressValue = 0 }
            // The user is at the app when they press Stop.
            // Notify only when the run was not stopped by the user.
            if !stopped {
                // A lone join was already announced above by the join alerts (D-538).
                if !aloneJoin {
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

    /// Every worker switch that comes from Settings, read now. A job takes a copy of this when it is added and gives it back to the
    /// worker when it runs, so changing Settings while the job waits does not change it (D-518). It leaves out the app's own version
    /// text, the Auro-3D value (frozen separately, #506) and the sound settings (frozen separately, D-400).
    nonisolated static func settingsEnvironment() -> [String: String] {
        // Starts empty: only the Settings-derived switches below go in.
        var environment: [String: String] = [:]
        // AAC encoder chosen in Settings, defaulting to the fdk-aac library.
        environment["MEEDYA_AAC_ENCODER"] = UserDefaults.standard.string(forKey: AudioSettings.encoderKey)
            ?? "libfdk_aac"
        // How surround sound is folded into fewer speakers (#793); a job's own "downmix_style" wins over this.
        environment["MEEDYA_DOWNMIX_STYLE"] = DownmixStyle.setting()
        // Quality level for fdk variable bitrate.
        let vbrMode = UserDefaults.standard.integer(forKey: AudioSettings.vbrKey)
        // Only 1 to 5 are valid; anything else falls back to 3.
        environment["MEEDYA_FDK_VBR"] = String((1...5).contains(vbrMode) ? vbrMode : 3)
        // Default names for tracks.
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        // Which closed-caption formats are on by default, as a comma-separated list.
        environment["MEEDYA_CEA_DEFAULTS"] = SubtitleDefaults.captionFormats.map(String.init).joined(separator: ",")
        // Whether MP4 output is arranged for web streaming (moov box first).
        environment["MEEDYA_WEB_OPTIMISED"] = RemuxSettings.makesWebOptimised ? "1" : "0"
        // The second-eye check switch (D-298): "1" on, "0" off.
        environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
        // The picture-subtitle cleanup switch (D-300 step 3): "1" on, "0" off. The main job is the one that reads picture subtitles.
        environment[OcrCleanupSetting.environmentKey] = OcrCleanupSetting.isOn ? "1" : "0"
        // The sing-along text switches (D-447): brighten the colours, and make the text for MKV files.
        environment[SingAlongBrightenSetting.environmentKey] = SingAlongBrightenSetting.isOn ? "1" : "0"
        environment[SingAlongTextSetting.environmentKey] = SingAlongTextSetting.isOn ? "1" : "0"
        // Whether to also save the pictures Plex and Infuse look for (D-616): "1" on, "0" off.
        environment[VideoNamedPictureSetting.environmentKey] = VideoNamedPictureSetting.isOn ? "1" : "0"
        // Whether to write the .nfo file beside each video (D-622): "1" on, "0" off.
        environment[SaveNfoSetting.environmentKey] = SaveNfoSetting.isOn ? "1" : "0"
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
        return environment
    }

    /// The environment every worker process gets: this app's, plus the worker's switches. `protectUnchecked` is the value a
    /// queued job froze when it was added; nil reads the setting now. `frozen` is the Settings switches the job froze when it was
    /// added (settingsEnvironment); nil reads them now.
    private func workerEnvironment(protectUnchecked: Bool?, audio: FrozenAudio? = nil, frozen: [String: String]? = nil) -> [String: String] {
        // Start from the app's environment and add the worker's switches.
        var environment = FFmpegChoiceSetting.workerBase()
        // The Settings switches: the job's own copy, or the ones in force now.
        environment.merge(frozen ?? Self.settingsEnvironment()) { _, new in new }
        // App version text, for logs and tags the worker writes.
        environment["MEEDYA_APP_VERSION"] = appVersionDetail
        // Whether Auro-3D tracks that could not be examined are kept as they are.
        // A queued job passes the value it froze when it was added; everything else reads the setting now.
        environment["MEEDYA_PROTECT_UNCHECKED_AURO"] = (protectUnchecked ?? AudioSettings.protectsUnchecked) ? "1" : "0"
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
                     frozen: [String: String]? = nil,
                     update: (Double) -> Void) async -> Bool {
        // The worker is told this copy's number, launch ID and whether another copy is open (D-326).
        ThisCopy.exportEnvironment()
        // A new worker run: lines an earlier run of this join attempt showed are not shown again (D-561).
        logRepeats.startRun()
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
        worker.environment = workerEnvironment(protectUnchecked: protectUnchecked, audio: audio, frozen: frozen)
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
        discSavedByWorker = nil
        layoutResultByWorker = nil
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
                // A join job refused or failed and says why (b110, A1); only this run's token counts. The box is shown when the job ends.
                } else if line.hasPrefix(JoinCheckLines.refusedMark) {
                    if let refusal = JoinRefusalLine.parse(line, token: runToken) { lastJoinRefusal = refusal }
                // How the job ended, said by the worker; kept for the closing summary and never shown as text (a line without this run's token is dropped).
                } else if line.hasPrefix(RunSummaryLine.mark) {
                    if let summary = RunSummaryLine.parse(line, token: runToken) { workerRunSummary = summary }
                // A metadata save is in place; only this run's token counts, so a file's own text cannot forge it.
                } else if line.hasPrefix("MEEDYA_SAVED=\(runToken):") {
                    // Keep the path for the queue loop.
                    savedByWorker = String(line.dropFirst("MEEDYA_SAVED=\(runToken):".count))
                // A disc save is in place; only this run's token counts. Its real file name and note replace the planned ones.
                } else if line.hasPrefix("MEEDYA_DISC_SAVED=\(runToken):") {
                    // The report is JSON after the token; a bad line is ignored.
                    let body = Data(line.dropFirst("MEEDYA_DISC_SAVED=\(runToken):".count).utf8)
                    if let report = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
                       let path = report["destination"] as? String, !path.isEmpty {
                        discSavedByWorker = (path, (report["note"] as? String).flatMap { $0.isEmpty ? nil : $0 })
                    }
                // A Fix Streaming Layout run's result; only this run's token counts (D-596).
                } else if line.hasPrefix("MEEDYA_LAYOUT_RESULT=") {
                    if let result = LayoutFix.decodeResult(line: line, token: runToken) { layoutResultByWorker = result }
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
                    // Show in the Run Log: the app writes the header itself, and a join shows a line once for each attempt (D-561).
                    if !RunLogText.isWorkerVersionLine(line), activeJob?.jobKind != .join || logRepeats.shows(line) {
                        appendToTranscript(line + "\n")
                    }
                    // Lines that are warnings, counted for the closing summary.
                    if line.lowercased().hasPrefix("warning") || line.hasPrefix("Metadata warning: ") { jobWarnings.append(line) }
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

/// Posts the join alerts (D-538): a notification and a Dock bounce when a join finishes, fails or needs an answer while another
/// app is in front. The words and the "when" come from `JoinAlerts`; this class only does what that says.
@MainActor
final class JoinNotifier: NSObject, UNUserNotificationCenterDelegate {
    /// The one notifier.
    static let shared = JoinNotifier()
    /// The kinds already posted for the join now running, so each is posted once.
    private var sent: Set<JoinAlertKind> = []
    /// Whether the person stopped this join (nothing is said about a join they cancelled).
    var cancelled = false

    /// A new join starts: forget what was posted for the last one.
    func beginJoin() { sent = []; cancelled = false }

    /// Sets this class up as the notification delegate and registers the Show in Finder button. Called once at launch.
    func install() {
        // Notifications need a real app bundle.
        guard Bundle.main.bundleIdentifier != nil else { return }
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let show = UNNotificationAction(identifier: JoinAlerts.showActionID, title: JoinAlerts.showInFinderTitle, options: [.foreground])
        center.setNotificationCategories([UNNotificationCategory(identifier: JoinAlerts.finishedCategory, actions: [show],
                                                                 intentIdentifiers: [], options: [])])
    }

    /// Says something about the join if the rules allow it: bounces the Dock icon and posts a notification.
    /// - Parameters match `JoinAlerts.alert`; the app being in front and the cancel flag are read here.
    func tell(_ kind: JoinAlertKind, name: String? = nil, reason: String? = nil, savedPath: String? = nil) {
        let exists = savedPath.map { FileManager.default.fileExists(atPath: $0) } ?? true
        guard let alert = JoinAlerts.alert(kind: kind, name: name, reason: reason, savedPath: savedPath, fileExists: exists,
                                           appIsActive: NSApplication.shared.isActive, cancelled: cancelled, alreadySent: sent) else { return }
        sent.insert(kind)
        // The Dock bounce never depends on permission.
        switch alert.bounce {
        case .none: break
        case .untilAttended: NSApplication.shared.requestUserAttention(.criticalRequest)
        case .once: NSApplication.shared.requestUserAttention(.informationalRequest)
        }
        // No notification without a bundle identifier.
        guard Bundle.main.bundleIdentifier != nil else { return }
        let content = UNMutableNotificationContent()
        content.title = InstanceSlots.notificationPrefix(number: ThisCopy.number) + alert.title
        content.body = alert.body
        content.sound = .default
        if let path = alert.revealPath {
            content.categoryIdentifier = JoinAlerts.finishedCategory
            content.userInfo = [JoinAlerts.pathKey: path]
        }
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        let center = UNUserNotificationCenter.current()
        // Permission is asked the first time an alert would show, and never holds the job up.
        center.getNotificationSettings { settings in
            let allowed = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
            switch JoinAlerts.permissionStep(authorized: allowed, undecided: settings.authorizationStatus == .notDetermined) {
            case .post: center.add(request)
            case .askThenPost:
                center.requestAuthorization(options: [.alert, .sound]) { granted, _ in if granted { center.add(request) } }
            case .silent: break
            }
        }
    }

    /// The person pressed Show in Finder (or the notice itself) on a finished notice: the file is shown, or its folder, or a sentence says both are gone.
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        let path = response.notification.request.content.userInfo[JoinAlerts.pathKey] as? String
        DispatchQueue.main.async {
            if let path { MainActor.assumeIsolated { Self.show(path) } }
            completionHandler()
        }
    }

    /// Reveals the saved file, opens its folder when the file has gone, or says nothing is left.
    private static func show(_ path: String) {
        let manager = FileManager.default
        let folder = (path as NSString).deletingLastPathComponent
        let folderThere = { var isFolder: ObjCBool = false; return manager.fileExists(atPath: folder, isDirectory: &isFolder) && isFolder.boolValue }()
        switch JoinAlerts.finderAction(fileExists: manager.fileExists(atPath: path), folderExists: folderThere) {
        case .revealFile: NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        case .openFolder:
            NSWorkspace.shared.open(URL(fileURLWithPath: folder))
            informAboutGone(path, folderThere: true)
        case .nothingToShow: informAboutGone(path, folderThere: false)
        }
    }

    /// Tells the person the joined file has gone, in a window.
    private static func informAboutGone(_ path: String, folderThere: Bool) {
        let alert = NSAlert()
        alert.messageText = "The joined file has gone"
        alert.informativeText = JoinAlerts.goneMessage(path: path, folderExists: folderThere)
        alert.addButton(withTitle: "OK")
        alert.runModal()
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
                // Join alerts: the notification delegate and the Show in Finder button (D-538).
                JoinNotifier.shared.install()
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
        // Nothing can be undone after quitting, so the chapter pictures kept for Undo are let go (D-534).
        Workflow.shared.releaseUndoSteps()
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
        // A Look Up & Tag save is writing a tagged copy (review M-3): asked like a running job, and never holding up a shut down.
        if LookUpWindows.isSaving {
            if !Workflow.shared.powerOffRequested {
                let alert = NSAlert()
                alert.messageText = "Stop saving?"
                alert.informativeText = "A Look Up & Tag window is still writing its tagged copy. Stop and Quit ends it: the unfinished copy is removed and your file is not changed."
                alert.addButton(withTitle: "Keep Saving")
                alert.addButton(withTitle: "Stop and Quit")
                guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
            }
            // With a job running too, the save is stopped only after that job's own question is answered "Stop and Quit" (below), so
            // "Keep Running" cancels the quit and loses nothing (the save carries on).
            if !Workflow.shared.running { LookUpWindows.stopAll() }
            // With no other job to stop, give the save a few seconds to take its unfinished copy away, then quit.
            if !Workflow.shared.running {
                Workflow.shared.stopMeasuring()
                ChapterEditorModel.stopWorkers()
                Task { @MainActor in
                    var waited = 0
                    while LookUpWindows.isSaving && waited < 50 { try? await Task.sleep(nanoseconds: 100_000_000); waited += 1 }
                    NSApp.reply(toApplicationShouldTerminate: true)
                }
                return .terminateLater
            }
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
            // A Look Up save running beside the job is stopped too, so it does not outlive the shutdown.
            LookUpWindows.stopAll()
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
            // A Look Up save is ended with the job, now that both questions have been answered.
            LookUpWindows.stopAll()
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
    // What to do with the cover picture when saved (D-544); .keep is no change.
    @Published var cover: CoverChoice = .keep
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
        cover = .keep
        // Leave edit mode.
        editing = false
    }

    /// True when anything has been changed, so the save button can be enabled.
    var hasEdits: Bool {
        !fields.isEmpty || !tracks.isEmpty || !trackProperties.isEmpty || !custom.isEmpty || !marks.isEmpty || cover.isChange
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
    // Reads and shows the file's own cover picture (D-544).
    @StateObject private var coverModel = CoverPictureModel()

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
            // Reads the file's own cover picture whenever a different file or a new version of it is shown (D-544).
            .task(id: document.revision) {
                if let source = workflow.metadataSource { coverModel.load(script: workflow.engine, source: source) }
            }
            // Stops a read that is still going when the tab closes.
            .onDisappear { coverModel.cancel() }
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
                            // The file's cover picture, with Replace… and Remove (D-544).
                            CoverPictureRow(model: coverModel, choice: $draft.cover, editing: draft.editing,
                                            canChange: document.readOnlyReason == nil && !workflow.metadataLocked && !workflow.running,
                                            beginEditing: { workflow.beginMetadataEditing(); return workflow.metadataDraft.editing })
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
            // The Run Log is docked under the Metadata tab, and a failure opens it (D-560).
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
                    // The same look-up in one window instead of a chain of pop-ups (D-537).
                    Button("Look Up & Tag in a Window…", action: workflow.openLookUpWindow)
                        .disabled(document.readOnlyReason != nil)
                        .help("Search the catalogues, choose the match, pictures and save folder together in one window.")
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

// ---- QueueEditorSelection ----
// Wraps the URL of the listed file whose options sheet is open. Identifiable (id = the URL itself) so SwiftUI
// can drive a sheet(item:) from it: the sheet shows while a selection exists and closes when it is nil.
// See https://developer.apple.com/documentation/swiftui/view
/// Identifies which file owns the open options sheet.
struct QueueEditorSelection: Identifiable {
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
    private var editing: Bool { workflow.editor != nil || workflow.trimming != nil || workflow.trimmingRemux != nil || workflow.chapterTarget != nil }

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
            // Command-I shows the Properties of the row selected in the Remuxing list (D-533).
            Button("Show Properties for Selected File") {
                if let source = workflow.selectedSource { workflow.showProperties(of: source) }
            }
            .keyboardShortcut("i")
            .disabled(editing || workflow.tab != .remuxing || !workflow.canShowPropertiesOfSelectedSource)
            Divider()
            // Run the current files now. Needs `canRemuxAllNow` (ready files, tools present, nothing running).
            Button(workflow.remuxAllNowLabel) { workflow.remuxAllNow() }
                .disabled(editing || !workflow.canRemuxAllNow)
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
            // Rewrites existing MP4, M4V, M4A and MOV files, one by one, so players start quickly (D-596); a question comes first.
            Button("Fix Streaming Layout…") { workflow.chooseLayoutFix() }
                .disabled(editing || !workflow.canFixLayout)
                .help("Choose MP4, M4V, M4A or MOV files, or folders of them. Pictures, sound and subtitles stay exactly the same; only the order they are stored in changes, so players start quickly and do not stall. You are asked before anything is changed.")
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
    @StateObject var workflow = Workflow.shared
    // Whether joining looks up catalogue titles online; off by default.
    @AppStorage(JoinLookup.key) private var joinLookup = false
    // Read here so that the New Instance menu command follows the setting at once.
    @AppStorage(InstanceSlots.settingKey) private var allowMoreCopies = false
    // Read here so that the Auro-3D lines follow the setting as soon as it changes.
    // Whether unchecked Auro-3D audio is protected (kept untouched); on by default.
    @AppStorage(AudioSettings.protectUncheckedKey) var protectUnchecked = true

    // Runs once at launch.
    init() {
        // Moves preferences from the old app name's settings into the current ones, so users keep their choices.
        // Only copy 1 does it: it replaces the whole settings domain (D-326).
        if ThisCopy.number == 1 { AppIdentity.migratePreferences() }
    }

    /// A tab's content with the shared Run Log docked under it (D-560).
    private func docked<Content: View>(_ tab: String, @ViewBuilder content: () -> Content) -> some View {
        RunLogDock(tab: tab, transcript: workflow.transcript, follow: $workflow.followLog, attention: workflow.runLogAttention,
                   actions: workflow.runLogActions, content: content)
    }

    // The one-line status text under the queue: 'Inspecting files...' while looking at inputs, otherwise the Workflow status.
    private var queueStatus: some View {
        // Inspection text is shown only when no job is running, so a running job's own status is not hidden.
        // While files are read the line says which one and how many (D-526); otherwise the Workflow status.
        Text(workflow.inspecting && !workflow.running ? (workflow.readingNote ?? "Inspecting files…") : workflow.status)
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
            // Ends the reading of files; only the worker this app started for the file being read is ended (D-526).
            if workflow.inspecting {
                Button(workflow.stoppingReading ? "Stopping…" : "Stop Reading", action: workflow.stopReading)
                    .disabled(workflow.stoppingReading)
                    .help("Stop reading the files. Files already read stay ready; the others can be read again with Try Again.")
                    .accessibilityLabel("Stop reading the files")
            }
            // Opens the folder(s) holding the last job's output; the label is plural when more than one folder was used.
            Button(workflow.lastOutputFolders.count > 1 ? "Open Output Folders" : "Open Output Folder",
                   action: workflow.openOutput)
                // Nothing to open, or a job is still writing, disables it.
                .disabled(workflow.lastOutputFolders.isEmpty || workflow.running)
            // Show the Stop button only while there is an active job.
            if workflow.activeJob != nil { stopButton }
            // Remux Now / Remux All Now (N): primaryWorkflowButton marks which button is the highlighted main action (D-529).
            primaryWorkflowButton(Button(workflow.remuxAllNowLabel, action: workflow.remuxAllNow))
                // Return key triggers it when it is possible; otherwise nil gives Return to another button.
                .keyboardShortcut(workflow.canRemuxAllNow ? .defaultAction : nil)
                // Disabled when nothing is ready to remux.
                .disabled(!workflow.canRemuxAllNow)
                // The tooltip says what it does (including that waiting jobs run too), or why it is grey.
                .help(workflow.remuxAllNowHelp)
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
            primaryWorkflowButton(Button("Run Queue") { workflow.runQueue() })
                // Return key goes to Run Queue only when Remux Now is not possible (the opposite of the Remux Now rule).
                .keyboardShortcut(workflow.canRemuxAllNow ? nil : .defaultAction)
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
    func fileMenu(_ source: URL, joinTrim: (() -> Void)? = nil) -> some View {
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
        // Needs an idle app or a running queue (D-528) and a finished inspection of this file (the chapter list comes from it).
        .disabled(!workflow.editsAllowedNow || workflow.inspecting || workflow.inspections[source] == nil)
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
            workflow.openTrim(of: source)
        }
        // Needs an idle app or a running queue (D-528) and a finished inspection (duration and frame rate are needed to trim).
        .disabled(!workflow.editsAllowedNow || workflow.isUnsettled(source) || workflow.inspections[source] == nil)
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
        // Repairs this one file's streaming layout after a question (D-596); only for the types it can repair.
        if LayoutFix.accepts(source) {
            Button("Fix Streaming Layout…") { workflow.fixLayout(of: [source]) }
                .disabled(!workflow.canFixLayout)
                .help("Rewrite this file so players start quickly and do not stall. Pictures, sound and subtitles stay exactly the same. You are asked before anything is changed.")
        }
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

    /// The shared options, and the jobs that stopped or are waiting, in the middle part that takes the remaining room.
    /// Middle part of the Remuxing column; the result builder (@ViewBuilder) lets it list several sibling views. Reads Workflow only.
    @ViewBuilder private var batchContent: some View {
        // Show the Batch Defaults box only when there are input files.
        if !workflow.sources.isEmpty {
            // GroupBox draws a titled panel (title comes from the label: closure at the end).
            GroupBox {
                // Vertical stack inside the box.
                VStack(alignment: .leading, spacing: 8) {
                    // Plain count sentence for the user.
                    Text(OptionGroup.scopeLine(own: workflow.overrides.count, total: workflow.sources.count))
                        // Caption size.
                        .font(.caption)
                        // Grey, secondary.
                        .foregroundStyle(.secondary)
                    // When the Add Dolby Vision option is on...
                    if workflow.options.hdr.addDolbyVision {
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
                                        addScopeOffer: workflow.batchAddScopeOffer(),
                                        // The choices sit under headings that open and close; a heading marks the choices that differ from Settings (D-524, D-525).
                                        grouped: true, differing: workflow.batchChoicesDifferingFromSettings)
                    // My Defaults and Reset (D-525).
                    HStack(spacing: 10) {
                        // Stores the present choices as the starting point for new batches. Replacing and trashing originals are never stored.
                        Button("Save as My Defaults") { workflow.saveMyDefaults() }
                            .help("Use these choices as the starting point for new batches. Choices that replace or trash your original files are never saved.")
                            .accessibilityLabel("Save these choices as My Defaults")
                        // Returns to My Defaults, or to the Settings values when none were saved.
                        Button("Reset") { workflow.resetBatchDefaults() }
                            .help("Return these choices to My Defaults, or to the Settings and built-in values when none were saved. Choices made for single files are not changed.")
                            .accessibilityLabel("Reset the Batch Defaults")
                        Spacer()
                    }
                    .controlSize(.small)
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
        // Each row locks itself until its own file is read (D-526), so a finished file can be used while others are still read.
        ThreePartColumn(header: { inputHeader }, rows: { inputRows },
                        // batch part is likewise disabled while inspecting.
                        batch: { batchContent.disabled(workflow.inspecting) },
                        // The destination chooser and action buttons.
                        controls: { destinationAndActions },
                        // The log pane follows the newest output when followLog is on (two-way binding).
                        log: { RunLogPane(transcript: workflow.transcript, follow: $workflow.followLog, actions: workflow.runLogActions) })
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
                destinationExtension: workflow.effectiveOptions(for: source).format.lowercased(),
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

    // Opens the trim player on a clip: selects it so the player opens on it, then shows the sheet (the row's Trim… button and its menu item).
    private func openTrim(_ entry: JoinClip) {
        workflow.joinSelection = entry.id
        workflow.trimming = TrimTarget(id: entry.id)
    }

    // Which Start or End box of the Joining list has the keyboard, so its notes wait until the person has left it (D-540).
    @FocusState private var joinFocus: JoinBoxFocus?

    // Builds a two-way Binding to one text field (start or end) of a clip's trim range in the join list. Parameters: clip is the join clip's id; field is a key path naming which String property of ClipRange (start or end) to use. Returns a Binding the text field reads and writes.
    private func joinTime(_ clip: UUID, _ field: WritableKeyPath<ClipRange, String>) -> Binding<String> {
        // Getter: reads the field from the stored range, or from a blank ClipRange when none exists yet; [keyPath: field] reads through the key path.
        Binding(get: { (workflow.joinRanges[clip] ?? ClipRange())[keyPath: field] },
                // Setter: writes the typed text, creating an empty range first ('default:'), so a field never needs the dictionary entry to exist beforehand.
                set: { text in
                    // What the boxes hold now, before this keystroke (the typed range is kept only while it matches them).
                    let before = workflow.joinRanges[clip] ?? ClipRange()
                    var typed = TypedRange.synced(existing: workflow.joinTyped[clip], start: before.start, end: before.end,
                                                  unit: TrimUnit(jobText: workflow.joinUnit))
                    // This edit replaces what was originally typed for that box (D-540): a later switch converts from it.
                    typed.edit(field == \ClipRange.start ? .start : .end, text: text)
                    workflow.joinTyped[clip] = typed
                    workflow.joinRanges[clip, default: ClipRange()][keyPath: field] = text
                })
    }

    /// The notes under a clip's Start and End boxes: the worker's own sentences for a time it cannot read, a start past the end and so on.
    /// They show once the person has left the boxes (not while one is being typed in), plus the notes of a refused Time/Frame switch, which always show.
    /// - Parameters:
    ///   - entry: the join clip.
    ///   - editing: true while one of this clip's boxes has the keyboard.
    /// - Returns: up to two plain lines ("Start: ...", "End: ..."), empty when there is nothing to say.
    private func joinBoxNotes(_ entry: JoinClip, editing: Bool) -> [String] {
        var lines: [String] = []
        // A refused switch: the person's text is still there, and these say why it could not be converted.
        if let refused = workflow.joinSwitchNotes[entry.id] {
            lines += [JoinClipRows.noteLine(refused.start, box: "Start"), JoinClipRows.noteLine(refused.end, box: "End")].compactMap { $0 }
        }
        // The live check, held back while the person is still typing in this clip's boxes.
        if !editing, lines.isEmpty {
            let range = workflow.joinRanges[entry.id] ?? ClipRange()
            let notes = JoinClipRows.notes(state: workflow.joinClipFacts[entry.url] ?? .reading, start: range.start, end: range.end,
                                           unit: TrimUnit(jobText: workflow.joinUnit))
            lines += [JoinClipRows.noteLine(notes.start, box: "Start"), JoinClipRows.noteLine(notes.end, box: "End")].compactMap { $0 }
        }
        return lines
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

    /// The total playing time of the joined file and, when some clips could not be read, one plain line saying so (D-536, #699).
    /// Nothing shows for an empty list or while the worker is still reading a length.
    @ViewBuilder private var joinLengthLines: some View {
        // Each clip's state and typed range, in list order; a clip not asked about yet counts as being read.
        let rows = workflow.joinList.map { entry in
            (state: workflow.joinClipFacts[entry.url] ?? ClipFactsState.reading, start: workflow.joinRanges[entry.id]?.start ?? "",
             end: workflow.joinRanges[entry.id]?.end ?? "")
        }
        let unit = TrimUnit(jobText: workflow.joinUnit)
        // The total line.
        if let total = JoinClipRows.totalLine(rows: rows, unit: unit) {
            Text(total).font(.callout).monospacedDigit().foregroundStyle(.secondary)
        }
        // The line about clips that could not be read.
        if let skipped = JoinClipRows.unreadableLine(count: JoinClipRows.unreadableCount(rows.map(\.state))) {
            Text(skipped).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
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
                            // The clip's playing time, and what the typed Start and End keep of it (D-536), once the worker has been asked.
                            if let state = workflow.joinClipFacts[clip] {
                                // Small and grey, like the folder line; the digits do not jump about as they change.
                                Text(JoinClipRows.rowText(state: state, start: workflow.joinRanges[entry.id]?.start ?? "",
                                                          end: workflow.joinRanges[entry.id]?.end ?? "", unit: TrimUnit(jobText: workflow.joinUnit)))
                                    .font(.caption).monospacedDigit().foregroundStyle(.secondary).lineLimit(1)
                                    // VoiceOver reads it as the clip's length.
                                    .accessibilityLabel("Length: " + JoinClipRows.rowText(state: state, start: workflow.joinRanges[entry.id]?.start ?? "",
                                                                                          end: workflow.joinRanges[entry.id]?.end ?? "", unit: TrimUnit(jobText: workflow.joinUnit)))
                            }
                            // The kept part as a shaded band with its words (D-541): colour is never the only sign, and VoiceOver reads the value.
                            if let state = workflow.joinClipFacts[clip],
                               let band = JoinClipRows.band(state: state, start: workflow.joinRanges[entry.id]?.start ?? "",
                                                            end: workflow.joinRanges[entry.id]?.end ?? "", unit: TrimUnit(jobText: workflow.joinUnit)) {
                                KeptBandView(band: band)
                            }
                            // The notes about the typed Start and End, in plain words, once the boxes are left (D-540).
                            let boxNotes = joinBoxNotes(entry, editing: joinFocus?.clip == entry.id)
                            ForEach(boxNotes, id: \.self) { line in
                                Text(line).font(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                                    .accessibilityLabel("Note for \(clip.lastPathComponent): \(line)")
                            }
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
                        // The name column never gets narrower than this, so the row's buttons fold into the menu first.
                        .frame(minWidth: 160, alignment: .leading)
                        // Gap.
                        Spacer()
                        // This clip's own buttons (D-536): Trim..., Use Again and Remove act on THIS row, not on a hidden selection.
                        // When the row is too narrow they fold into one menu.
                        ViewThatFits(in: .horizontal) {
                            // Wide: three buttons.
                            HStack(spacing: 6) {
                                // Opens the trim player on this clip.
                                Button("Trim…") { openTrim(entry) }
                                    .help("Play this clip and set its start and end")
                                    .accessibilityLabel("Preview and trim \(clip.lastPathComponent)")
                                // Lists this clip's file again at the end, to use another section of it.
                                Button("Use Again") { workflow.repeatJoinClip(entry.id) }
                                    .help("List this clip again at the end, to use another part of it")
                                    .accessibilityLabel("Use \(clip.lastPathComponent) again at the end of the list")
                                // Takes this clip out of the list; the file itself is not touched.
                                Button { workflow.removeJoinClip(clip: entry.id) } label: { Image(systemName: "minus.circle") }
                                    .help("Remove this clip from the list (the file is not touched)")
                                    .accessibilityLabel("Remove \(clip.lastPathComponent) from the list")
                            }
                            // Narrow: the same three in one menu.
                            Menu {
                                Button("Trim…") { openTrim(entry) }
                                Button("Use Again") { workflow.repeatJoinClip(entry.id) }
                                Button("Remove") { workflow.removeJoinClip(clip: entry.id) }
                            } label: { Image(systemName: "ellipsis.circle") }
                                .menuStyle(.borderlessButton).fixedSize()
                                .help("Trim, use again or remove this clip")
                                .accessibilityLabel("Actions for \(clip.lastPathComponent)")
                        }
                        // Offered its room first, so the buttons fold into the menu only when the name column would be squeezed below its minimum.
                        .layoutPriority(1)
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
                            .focused($joinFocus, equals: JoinBoxFocus(clip: entry.id, end: false))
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
                            .focused($joinFocus, equals: JoinBoxFocus(clip: entry.id, end: true))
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
                    // clipFacts: what the engine reported about each clip's length, for Play the Join.
                    clipFacts: { id in workflow.joinList.first { $0.id == id }.flatMap { workflow.joinClipFacts[$0.url] } },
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
            // The total playing time under the list, and one plain line when some clips could not be read (D-536).
            joinLengthLines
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
                Toggle(OptionText.lookup.title, isOn: $joinLookup)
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
                // Runs the join check without joining, so problems show before the join is queued (D-535). Not automatic: large files take time.
                Button("Check Clips", action: workflow.checkClips)
                    .disabled(workflow.running || workflow.inspecting || workflow.joinSources.isEmpty
                              || workflow.joinOrderProblem != nil || !workflow.joinNameUsable)
                    .help("Check whether the clips fit together, whether there is room and whether any questions will be asked. Nothing is saved.")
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
            // Why the join was refused, with the buttons that fit (D-539).
            if let box = workflow.joinRefusalBox {
                JoinRefusalBoxView(box: box, workflow: workflow)
            }
            // Extra information lines about the join (such as adjusted start points), one per line.
            ForEach(workflow.joinInformation, id: \.self) { line in
                // Small grey wrapping text.
                Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            // The details a finished join did not keep, with Show (b110 A6).
            if workflow.joinedFile != nil { AgreedDetailsLine(items: workflow.joinedAgreed, name: workflow.joinedFile?.lastPathComponent ?? "the join") }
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
        }
        // Margin around the whole tab. The Run Log is docked under the tab (D-560).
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
            primaryWorkflowButton(Button("Run Queue") { workflow.runQueue() })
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
                // One scrolling list: the job being processed, the waiting jobs (drag to reorder), stopped, held and finished jobs, each
                // under its own header (D-527).
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) {
                        // Failed jobs first, so a job added to the waiting list below can never push them out of sight (D-632).
                        if !FinishedRows.failed(workflow.finishedJobs).isEmpty { failedJobsList }
                        // Waiting jobs list (and the job being processed), full height.
                        if !workflow.pendingJobs.isEmpty || workflow.activeJob != nil {
                            // Expanded list that leaves the scrolling to the whole list.
                            pendingQueue(expanded: true, inList: true)
                        } else {
                            // Otherwise a note.
                            Text("No jobs waiting.").foregroundStyle(.secondary).padding(.horizontal, 16)
                        }
                        // Finished jobs when there are any.
                        if !FinishedRows.others(workflow.finishedJobs).isEmpty { finishedJobsList }
                        // Stopped jobs.
                        if !workflow.stoppedReviews.isEmpty { stoppedJobs }
                        // Held lookups.
                        if !workflow.heldLookups.isEmpty { heldLookups }
                    }
                }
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
                // The quiet line naming what the last add skipped, the same on every tab (D-546). No pop-up; it goes away by itself.
                if let note = workflow.droppedNote {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: "info.circle").foregroundStyle(.secondary).accessibilityHidden(true)
                        Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                        Spacer(minLength: 0)
                        Button { workflow.showDroppedNote(nil) } label: { Image(systemName: "xmark.circle") }
                            .buttonStyle(.plain).foregroundStyle(.secondary).accessibilityLabel("Dismiss this note").help("Dismiss")
                    }
                    .padding(.horizontal, 16).padding(.vertical, 4)
                }
                // Show the pane for the chosen tab.
                switch workflow.tab {
                // Joining.
                case .joining:
                    // Joining pane, with the Run Log docked under it (D-560).
                    docked("joining") { joiningPane }
                // Metadata.
                case .metadata:
                    // Metadata pane, with the Run Log docked under it.
                    docked("metadata") { metadataPane }
                // Queue.
                case .queue:
                    // Queue pane, with the Run Log docked under it.
                    docked("queue") { queuePane }
                // Properties.
                case .properties:
                    // Properties pane: only the folded bar of the Run Log, because the report needs its height.
                    docked("properties") { propertiesPane }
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
            // The review window of a join (D-522). Escape and Cancel end it without writing or queueing anything; a way of closing it that
            // does not go through the window's own buttons counts as Cancel.
            .sheet(item: Binding<JoinReviewModel?>(get: { workflow.joinReview }, set: { if $0 == nil { workflow.joinReview?.cancel() } })) { model in
                JoinReviewSheet(model: model)
                    // Guide button.
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Joining").padding(6) }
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
            // Fix Streaming Layout (D-596): reading, checking and the question. Cancel ends the check and changes nothing.
            .sheet(item: $workflow.layoutSession) { session in
                LayoutFixSheet(session: session, canAdd: workflow.canChangeWaitingJobs, cancel: { workflow.cancelLayout() },
                               addToQueue: { workflow.finishLayout(start: false) }, fixNow: { workflow.finishLayout(start: true) })
            }
            // "Use Options for Other Files…" from a row menu (D-532).
            .sheet(item: $workflow.copyOfferFromMenu) { selection in
                if let record = workflow.recordToCopy(from: selection.source) {
                    UseForOtherFilesSheet(source: selection.source, record: record,
                                          files: workflow.filesForOptionCopy(excluding: selection.source),
                                          copy: { workflow.copyOptions($0, to: $1) })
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
                                    apply: { workflow.saveOptions($0, for: selection.source) },
                                    // Starting custom name.
                                    initialName: workflow.customNames[selection.source],
                                    // preview: computes the output name for given options and typed name.
                                    preview: { workflow.previewOutput(selection.source, options: $0, typed: $1) },
                                    // saveName: stores the typed name.
                                    saveName: { workflow.customNames[selection.source] = $0 },
                                    // Use for Other Files…: what would be copied, who can receive it, and the copy itself (D-532).
                                    copyRecord: { workflow.recordToCopy(from: selection.source, chosen: $0) },
                                    otherFiles: workflow.filesForOptionCopy(excluding: selection.source),
                                    copyTo: { workflow.copyOptions($0, to: $1) })
                    // Guide button.
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Remuxing").padding(6) }
                }
            }
        }
        // Default window size.
        .defaultSize(width: 820, height: 780)
        // App-wide menu commands.
        .commands {
            // Main app menu commands.
            AppCommands(workflow: workflow, allowsMoreCopies: allowMoreCopies)
            // Chapter menu commands.
            ChapterCommands(workflow: workflow)
        }
        // The Run Log in its own window (D-560), for example on another screen. It shows the same shared log.
        Window("Run Log", id: RunLogDockRules.windowID) {
            RunLogPane(transcript: workflow.transcript, follow: $workflow.followLog, inWindow: true, actions: workflow.runLogActions)
                .frame(minWidth: 480, minHeight: 240)
        }
        .defaultSize(width: 760, height: 420)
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

