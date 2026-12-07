// Present the macOS workflows and coordinate the separate verification worker.
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import ApplicationServices
import SwiftUI
import UniformTypeIdentifiers
import UserNotifications

/// Defines the preference keys shared by batch naming controls and the Advanced worker.
private enum TrackTitleDefaults {
    static let video = "renameVideoTitles"
    static let audio = "renameAudioTitles"
    static let subtitle = "renameSubtitleTitles"

    static var selected: String {
        [(video, "video"), (audio, "audio"), (subtitle, "subtitle")]
            .filter { UserDefaults.standard.bool(forKey: $0.0) }
            .map { $0.1 }
            .joined(separator: ",")
    }
}

/// Stores new-batch subtitle retention and independent caption-generation defaults.
private enum SubtitleDefaults {
    static let keep = "keepSubtitlesByDefault"
    static let cea608 = "createCEA608ByDefault"
    static let cea708 = "createCEA708ByDefault"

    static var keepsSubtitles: Bool { UserDefaults.standard.object(forKey: keep) as? Bool ?? true }

    static var captionFormats: [Int] {
        [(cea608, 608), (cea708, 708)].compactMap { UserDefaults.standard.bool(forKey: $0.0) ? $0.1 : nil }
    }
}

/// Lets the user set the starting subtitle and caption choices for new work.
private struct SubtitleSettings: View {
    @AppStorage(SubtitleDefaults.keep) private var keep = true
    @AppStorage(SubtitleDefaults.cea608) private var cea608 = false
    @AppStorage(SubtitleDefaults.cea708) private var cea708 = false

    var body: some View {
        SettingsPage(title: SettingsSection.subtitles.title) {
            Toggle("Keep subtitles and captions in new batches", isOn: $keep)
            Toggle("Create CEA-608 when supported", isOn: $cea608)
            Toggle("Create CEA-708 when supported", isOn: $cea708)
            SettingNote(summary: "These choices apply to new batches. Saved presets and per-file choices take precedence.",
                        detail: "CEA choices apply to new batches and preselect eligible formats in Advanced. MP4 and MOV use separate tracks. MKV embeds captions in compatible video. Saved presets and per-file choices take precedence.")
        }
    }
}

/// Stores the preferred AAC encoder and exposes its adjustable quality mode.
private struct AudioSettings: View {
    static let encoderKey = "preferredAACEncoder"
    static let vbrKey = "fdkAACVBRMode"
    static let protectUncheckedKey = "protectUncheckedAuroTracks"
    @AppStorage(Self.encoderKey) private var encoder = "libfdk_aac"
    @AppStorage(Self.vbrKey) private var vbrMode = 3
    @AppStorage(Self.protectUncheckedKey) private var protectUnchecked = true
    @AppStorage(SpeakerFallback.key) private var speakerFallback = SpeakerFallback.standard

    /// On unless the user switched it off.
    static var protectsUnchecked: Bool {
        UserDefaults.standard.object(forKey: protectUncheckedKey) as? Bool ?? true
    }

    var body: some View {
        SettingsPage(title: SettingsSection.audio.title) {
            Picker("Preferred AAC encoder", selection: $encoder) {
                Text("Fraunhofer FDK AAC (Default)").tag("libfdk_aac")
                Text("Apple AudioToolbox AAC").tag("aac_at")
            }
            SettingNote(summary: "The app uses the other encoder if your preferred encoder is unavailable.")
            Picker("FDK AAC VBR mode", selection: $vbrMode) {
                ForEach(1...5, id: \.self) { mode in
                    Text(mode == 3 ? "3 (Default)" : "\(mode)").tag(mode)
                }
            }
            SettingNote(summary: "Applies when FDK AAC is used. Higher modes generally use more data.")
            Picker("When ALAC cannot hold the speakers", selection: Binding(
                get: { SpeakerFallback.all.contains(speakerFallback) ? speakerFallback : SpeakerFallback.standard },
                set: { speakerFallback = $0 })) {
                ForEach(SpeakerFallback.all, id: \.self) { Text(SpeakerFallback.title($0)).tag($0) }
            }
            SettingNote(summary: "An ordinary 7.1 mix does not fit ALAC. Each file can override this in Edit Options.",
                        detail: "ALAC holds only some speaker layouts. An ordinary 7.1 mix does not fit, so by default the app adds a "
                        + "FLAC copy with exactly the same speakers and an ALAC copy marked 7.1 wide, whose side surrounds "
                        + "play from the front on Apple players. MOV cannot hold FLAC, so it gets the ALAC copy only. Nothing "
                        + "is mixed down unless you choose that. Each file can override this in Edit Options.")
            Toggle("Protect tracks that can't be checked", isOn: $protectUnchecked)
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
    @State private var place = InstallPlace.Where.development
    @AppStorage(AwakeKeeper.key) private var keepAwake = true
    @AppStorage(CompletionChoice.key) private var whenFinished = CompletionChoice.nothing.rawValue
    @AppStorage(CompletionChoice.alsoIfFailedKey) private var alsoIfFailed = false
    @AppStorage(PropertiesLongLines.storageKey) private var longLines = PropertiesLongLines.wrap.rawValue
    @ObservedObject private var automation = AutomationModel.shared

    /// Why Sleep, Restart and Shut down are greyed out, with the way to allow them.
    private var automationNotice: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Sleep, Restart and Shut down are not available: macOS has not allowed MeedyaMuxer to control System "
                  + "Events. " + CompletionAvailability.help, systemImage: "exclamationmark.triangle")
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Sleep, Restart and Shut down are not available. " + CompletionAvailability.help)
            Button("Open Automation Settings…") {
                if let address = URL(string: AutomationStatus.settingsAddress) { NSWorkspace.shared.open(address) }
            }
        }
    }

    var body: some View {
        SettingsPage(title: SettingsSection.general.title) {
            Toggle("Keep the Mac awake while processing", isOn: $keepAwake)
                .onChange(of: keepAwake) { _ in AwakeKeeper.shared.settingChanged() }
                .help("While a job runs the Mac does not go to sleep. The screen may still turn off. On by default.")
            SettingNote(summary: "While a job runs, the Mac does not go to sleep. The screen may still turn off.",
                        detail: "While a join, remux, export, save or other job is running, the Mac does not go to sleep, so the work "
                        + "finishes. The screen may still turn off and lock. An app cannot stop a shut down, restart or logout "
                        + "you ask for (MeedyaMuxer then stops the job and removes its working files first), a forced shut down, "
                        + "closing the lid of a Mac on battery, or a power cut. Keeping a Mac awake uses battery.")
            Picker("When all queued jobs finish", selection: $whenFinished) {
                ForEach(CompletionChoice.allCases) { choice in
                    Text(CompletionAvailability.label(choice, automation.status)).tag(choice.rawValue)
                        .disabled(!CompletionAvailability.isAvailable(choice, automation.status) && choice.rawValue != whenFinished)
                }
            }
            .accessibilityHint(automation.status == .denied ? "Sleep, Restart and Shut down are not available. " + CompletionAvailability.help : "")
            .help("What the Mac does after the whole queue has finished. Do nothing unless you choose otherwise.")
            if automation.status == .denied { automationNotice }
            Toggle("Also if some jobs failed", isOn: $alsoIfFailed).disabled(whenFinished == CompletionChoice.nothing.rawValue)
                .help("Off: the Mac is only put to sleep, restarted or shut down when every job succeeded. Never after Stop.")
            SettingNote(summary: "Off unless you choose it. You get a \(CompletionRules.seconds) second countdown with a Cancel button first.",
                        detail: "Off unless you choose it. After the whole queue has run, and only if every job succeeded (or the box "
                        + "above is ticked), you get a countdown of \(CompletionRules.seconds) seconds with a Cancel button, "
                        + "and then macOS is asked to sleep, restart or shut down; other apps are asked to save first and can "
                        + "cancel it. Never after a stopped queue, and never while a chapter or metadata change is unsaved. It "
                        + "also happens on battery. The first time, macOS asks whether MeedyaMuxer may control System Events "
                        + "(Privacy & Security, Automation); if you say no, nothing happens and the Run Log says why.")
            Picker("Long lines in the Properties text views", selection: $longLines) {
                ForEach(PropertiesLongLines.allCases, id: \.self) { Text($0.rawValue).tag($0.rawValue) }
            }
            .help("The MediaInfo, FFprobe and Measurements views of the Properties tab. Wrap is the default.")
            SettingNote(summary: "Wrap is the default.", detail: "Wrap breaks a long line at spaces (and at \" / \" in encoder settings) and starts the next part under the "
                    + "value, so nothing is cut off. Scroll sideways keeps every line whole and adds a scroll bar. Copy and Save "
                    + "always keep each line whole. The same choice is in the Properties tab, beside View.")
            switch place {
            case .applications:
                Button("Move into Applications/MeedyaSuite…") {
                    InstallAlerts.offerMove(asked: true)
                    check()
                }
                SettingNote(summary: "Moves MeedyaMuxer into the MeedyaSuite folder in Applications and opens it again from there.",
                            detail: "Moves MeedyaMuxer into the MeedyaSuite folder in Applications, where the other MeedyaSuite apps "
                            + "go, and opens it again from there. It works the same either way.")
            case .copyFrom, .moveFrom:
                Button("Install into Applications/MeedyaSuite…") {
                    InstallAlerts.offerMove(asked: true)
                    check()
                }
                SettingNote(summary: "Puts MeedyaMuxer in the MeedyaSuite folder in Applications and opens it from there.")
            case .suite:
                SettingNote(summary: "MeedyaMuxer is in the MeedyaSuite folder in Applications.")
                Button("Look for Other Copies…") {
                    InstallFlow.askAboutOtherCopies(here: Bundle.main.bundleURL, applications: InstallPlace.applications,
                                                    ignoringKept: true, store: UserDefaults.standard, system: .live,
                                                    questions: InstallAlerts())
                }
            case .development:
                SettingNote(summary: "This copy is a development build, or is not a signed and notarised release, so it is not "
                            + "offered an install into Applications.")
            }
        }
        .onAppear {
            check()
            automation.refresh()
        }
    }

    private func check() {
        place = InstallPlace.place(of: Bundle.main.bundleURL, applications: InstallPlace.applications, system: .live)
    }
}

/// Stores opt-in defaults for source handling after a verified export.
private struct RemuxSettings: View {
    static let trashSourceKey = "trashSourceAfterExportByDefault"
    /// Keep the data a copy cannot hold (teletext, ad markers, timed ID3) in a file beside it. On unless switched off.
    static let dataSidecarKey = "keepDataSidecar"
    static var keepsDataSidecar: Bool { UserDefaults.standard.object(forKey: dataSidecarKey) as? Bool ?? true }
    /// Put the index of every new MP4, M4A and MOV file in front of its media data (D-116). On unless switched off.
    static let webOptimisedKey = WebOptimisedSetting.key
    static var makesWebOptimised: Bool { WebOptimisedSetting.isOn }
    @AppStorage(Self.webOptimisedKey) private var webOptimised = true
    @AppStorage(Self.trashSourceKey) private var trashSource = false
    @AppStorage(PictureShapeChoice.key) private var pictureShape = "longest"
    @AppStorage(Self.dataSidecarKey) private var dataSidecar = true
    @AppStorage(LossNotice.choiceKey) private var cosmeticChoice = LossNotice.askEveryTime

    var body: some View {
        SettingsPage(title: SettingsSection.remuxing.title) {
            Picker("When only cosmetic details would be lost", selection: Binding(
                get: { cosmeticChoice == LossNotice.continueAndList ? LossNotice.continueAndList : LossNotice.askEveryTime },
                set: { cosmeticChoice = $0 })) {
                Text("Ask every time (default)").tag(LossNotice.askEveryTime)
                Text("Continue and list them in the Run Log").tag(LossNotice.continueAndList)
            }
            SettingNote(summary: "Cosmetic means only a name, label or tag changes. The warning is still shown.",
                        detail: "Cosmetic means only a name, label or tag changes. The picture, sound and subtitles stay exactly the "
                        + "same. This never applies to details that affect playback or cannot be recovered, nor to a job "
                        + "that moves or replaces the original. The file still shows the warning, and the Run Log lists "
                        + "what was not kept.")
            Toggle("Move Source to Trash After Export", isOn: $trashSource)
            SettingNote(summary: "Applies to new batches. The source goes to the Trash after a verified export.",
                        detail: "Applies to new batches. The app moves the source to Trash after it publishes a verified export. Same-format replacement has its own option.")
            Toggle("Make MP4 and MOV files web-optimised", isOn: $webOptimised)
            SettingNote(summary: "Puts the file's index at the front so a player reading it over a network can start at once.",
                        detail: "Puts the index of every new MP4, M4A and MOV file at the front, so a player reading it over a network "
                        + "can start at once. It takes one extra pass over the file and needs about the file's size in free "
                        + "space; without room, the file is saved as it is and the Run Log says why. Saving an edit of an "
                        + "existing file (chapters, Metadata, track titles) follows this setting too, even if that means "
                        + "rewriting the file once; with it off, edits keep the layout. MKV files need no such step.")
            Toggle("Keep data a copy cannot hold in a file beside it", isOn: $dataSidecar)
            SettingNote(summary: "Teletext, ad markers and other data tracks are saved in a separate file ending in \"- data\".",
                        detail: "Teletext, ad markers and other data tracks of a TV recording cannot go into MKV, MP4 or MOV. They "
                        + "are saved as the recording's own packets, copied unchanged, in a transport stream file named after the "
                        + "copy, ending in \"- data\". The programme guide is not kept this way; its details become tags. "
                        + "Switch this off to leave them out; the Run Log says so.")
            Picker("When a recording changes picture shape (MKV)", selection: Binding(
                get: { PictureShapeChoice.setting(stored: pictureShape) },
                set: { pictureShape = $0 })) {
                ForEach(PictureShapeChoice.all, id: \.self) { Text(PictureShapeChoice.title($0)).tag($0) }
            }
            SettingNote(summary: "MP4 and MOV keep every shape. MKV can state only one.",
                        detail: "A television recording can switch between 4:3 and 16:9. MP4 and MOV keep every shape. MKV can "
                        + "state only one: the part shown longest, the first part, or the one you pick for each file. "
                        + "The Run Log says where the other shape is shown.")
        }
    }
}

/// How sections that start between keyframes are started, for joins (docs/plans/exact-starts.md 4.11, D-050).
private struct JoiningSettings: View {
    @AppStorage(StartChoice.mp4Key) private var mp4 = "automatic"
    @AppStorage(StartChoice.mkvKey) private var mkv = "automatic"

    var body: some View {
        SettingsPage(title: SettingsSection.joining.title) {
            Picker("Exact starts in MP4 and MOV", selection: $mp4) {
                Text("Automatic (Recommended)").tag("automatic")
                Text("Prefer hidden lead-in").tag("lead-in")
                Text("Prefer re-compression").tag("recompress")
                Text("Always start at a keyframe").tag("keyframe")
            }
            SettingNote(summary: "A section can start on the exact frame you chose, even between keyframes.",
                        detail: "A join can start a section on the exact frame you chose, even between keyframes. Automatic "
                        + "re-compresses the few frames in between without any loss where it can, and otherwise hides a "
                        + "lead-in. A hidden lead-in changes nothing in the pictures and plays exactly in Apple's players "
                        + "and FFmpeg-based players, but VLC may show a frame of the hidden part. Re-compression plays "
                        + "exactly in more players, and is slower and larger. A method that cannot be used for a section "
                        + "gives way to the next, and the Run Log says so.")
            Picker("Exact starts in MKV", selection: $mkv) {
                Text("Automatic (Recommended)").tag("automatic")
                Text("Always start at a keyframe").tag("keyframe")
            }
            SettingNote(summary: "Applies to joins and trims started after you change it.",
                        detail: "In MKV a section between keyframes can be started exactly by re-compressing the frames in "
                        + "between, for HEVC video. Applies to joins started after you change it. You can also choose a "
                        + "method for one section in the player.")
        }
    }
}

/// Lets the user select which track roles receive generated names by default.
private struct TrackTitleSettings: View {
    @AppStorage(TrackTitleDefaults.video) private var video = false
    @AppStorage(TrackTitleDefaults.audio) private var audio = false
    @AppStorage(TrackTitleDefaults.subtitle) private var subtitle = false

    var body: some View {
        SettingsPage(title: SettingsSection.trackTitles.title) {
            Toggle("Rename video tracks", isOn: $video)
                .help("Use resolution and detected HDR formats for video titles.")
            Toggle("Rename audio tracks", isOn: $audio)
                .help("Name main audio tracks by language, codec and channel layout. Keep contextual secondary titles.")
            Toggle("Rename subtitle and caption tracks", isOn: $subtitle)
                .help("Name subtitles and captions by language and role, including SDH.")
            SettingNote(summary: "These defaults apply to new queues and custom advanced remuxes. Saved presets use their own choices.")
        }
    }
}

/// Settings, Chapters: the one setting of the chapter editor so far (D-127).
private struct ChapterSettings: View {
    @AppStorage(ChapterPictureSettings.automaticKey) private var automatic = false
    @AppStorage(ChapterPictureSettings.showKey) private var show = true

    var body: some View {
        SettingsPage(title: SettingsSection.chapters.title) {
            Toggle("Give chapters without a picture the first frame of the chapter", isOn: $automatic)
                .help("When you save an MP4, MOV or M4V, each chapter with no picture gets the frame at its start. Off by default: it adds data to the file and needs a pass through the video.")
            Toggle("Show chapter pictures in the chapter list", isOn: $show)
            SettingNote(summary: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files.",
                        detail: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files. MKV, WebM, FLAC and Ogg cannot hold them, and the app lists each picture it leaves out before saving.")
        }
    }
}

/// Settings, Pictures (D-129, D-131, D-133): the picture sizes can only be LOWERED from the owner's numbers (5000 and 2160
/// pixels on the longest side), the offer to remove black bars, and whether the place a picture was taken is kept.
private struct PictureLimitSettings: View {
    @AppStorage(PictureSettings.coverKey) private var cover = PictureSettings.coverCeiling
    @AppStorage(PictureSettings.chapterKey) private var chapter = PictureSettings.chapterCeiling
    @AppStorage(PictureSettings.barsKey) private var bars = true
    @AppStorage(PictureSettings.locationKey) private var location = false

    var body: some View {
        SettingsPage(title: SettingsSection.pictures.title) {
            Stepper(value: $cover, in: PictureSettings.coverFloor...PictureSettings.coverCeiling, step: 100) {
                Text("Largest cover picture: \(cover) pixels")
            }
            Stepper(value: $chapter, in: PictureSettings.chapterFloor...PictureSettings.chapterCeiling, step: 80) {
                Text("Largest chapter picture: \(chapter) pixels")
            }
            SettingNote(summary: "The longest side of a picture the app makes is at most this many pixels. The numbers can only be made smaller.",
                        detail: "The longest side of a picture the app makes is at most this many pixels, and its shape is kept. The numbers "
                        + "start at their largest, \(PictureSettings.coverCeiling) for cover art and \(PictureSettings.chapterCeiling) for "
                        + "chapter pictures, and can only be made smaller: they keep reading a picture from running the Mac short of "
                        + "memory. Pictures that are already inside a file are copied as they are.")
            Toggle("Offer to remove black bars from chapter pictures", isOn: $bars)
            SettingNote(summary: "Adds Remove Black Bars… to a chapter's menu. Nothing is cropped unless you choose Remove Bars.",
                        detail: "Adds Remove Black Bars… to a chapter's menu. It shows the picture before and after, and nothing is cropped "
                        + "unless you choose Remove Bars.")
            Toggle("Keep the place a picture was taken", isOn: $location)
            SettingNote(summary: "Off by default. A picture normally loses its location (GPS) and the camera's serial number.",
                        detail: "Off by default. A picture you choose normally loses its location (GPS) and the camera's serial number, and "
                        + "nothing else in it changes. A picture that has to be converted never keeps them.")
        }
    }
}

private let appTitle = "MeedyaMuxer"

private let appVersion: String = {
    let info = Bundle.main.infoDictionary ?? [:]
    let version = info["CFBundleShortVersionString"] as? String ?? "unknown"
    let build = info["MacRemuxBuildID"] as? String ?? info["CFBundleVersion"] as? String
    return build.map { "v\(version) · build \($0)" } ?? "v\(version)"
}()

/// Carries the resolved options for one file to the worker.
private struct RemuxJob: Encodable {
    let source: String
    /// The reserved output path is resolved before the job joins the queue.
    let destination: String
    let subtitles: Bool
    /// Stores only the CEA formats compatible with the selected source and output.
    let cea_formats: [Int]
    let aac: Bool
    let lossless_codecs: [String]
    let alac_sources: [String: Int]
    let audio_changes: Bool
    let titles: [String]
    let package: Bool
    let overwrite: Bool
    let trash_source_after_export: Bool
    /// Recording and Matroska details the user agreed this output may leave behind.
    let accept_metadata_loss: [String]
    /// The same details in full, for the Run Log only. A worker without this field ignores it.
    let accept_losses: [LossItem]
    /// What to do for a track whose speakers ALAC cannot hold (D-109). A worker without this field ignores it.
    let speaker_fallback: String
    let lookup: Bool
    let trickplay: Bool
    let catalog_artwork: Bool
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
    let start: String
    let end: String
    let unit: String
    let method: String?
    let acceptedLosses: [String]
    let acceptedLossItems: [LossItem]
}

/// The file whose section is open in the trim player on the Remux tab.
private struct RemuxTrimTarget: Identifiable {
    let clip: JoinClip
    var id: UUID { clip.id }
}

/// Identifies the video stream and the exact HDR operations planned for it.
private struct HDRStreamJob: Encodable {
    let stream: Int
    let generate_dolby_vision: String?
    let strip_dolby_vision: Bool
    let strip_hdr10plus: Bool
}

/// Holds editable HDR selections independently from the inspection that validates them.
private struct HDRChoices: Equatable {
    var dolbyVisionFromHDR10Plus = false
    var dolbyVisionFromHDR10 = false
    var removeDolbyVision = false
    var removeHDR10Plus = false
}

/// Carries the worker’s per-video HDR summary, supported actions and blockers.
private struct VideoHDRInspection: Decodable {
    let stream: Int
    let track: Int
    let summary: String
    /// Contains worker-validated operation names, while reasons describes the unavailable ones.
    let eligible: Set<String>
    let reasons: [String: String]
}

/// Names the retained HDR format when the inspected tracks agree on the result.
private func dolbyVisionRemovalLabel(for videos: [VideoHDRInspection], alsoRemovingHDR10Plus: Bool) -> String {
    let eligible = videos.filter { $0.eligible.contains("strip-dv") }
    guard !eligible.isEmpty else { return "Remove Dolby Vision" }
    if alsoRemovingHDR10Plus || eligible.allSatisfy({ !$0.eligible.contains("strip-hdr10plus") }) {
        return "Remove Dolby Vision (Keep HDR10 Base)"
    }
    if eligible.allSatisfy({ $0.eligible.contains("strip-hdr10plus") }) {
        return "Remove Dolby Vision (Keep HDR10+)"
    }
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
    static let audio = ["m4a", "m4b", "qta", "mka", "weba", "mp3", "mp2", "mpa", "aac", "ac3", "eac3", "ec3", "ac4",
                        "dts", "dtshd", "thd", "truehd", "mlp", "flac", "wav", "aif", "aiff", "caf", "wma", "ogg",
                        "oga", "opus", "vorbis", "tta", "w64", "rf64", "bwf"]
    static let all = video + otherVideo + audio
    static let audioOutputs = ["M4A", "MP3", "OGG", "FLAC"]
    /// The order formats are listed in, and tried in when one must be chosen.
    static let outputs = ["MP4", "MKV", "MOV", "WEBM"] + audioOutputs
}

/// Holds batch defaults or a file-specific override until a job is prepared.
private struct QueueOptions {
    var format = "MP4"
    var isAudio: Bool { MediaTypes.audioOutputs.contains(format) }
    var includeSubtitles = SubtitleDefaults.keepsSubtitles
    var cea608 = SubtitleDefaults.captionFormats.contains(608)
    var cea708 = SubtitleDefaults.captionFormats.contains(708)
    var aac = true {
        didSet {
            if aac && !oldValue { audioChanges = true }
        }
    }
    var addALAC = false
    var addFLAC = false
    var audioChanges = true
    var package = true
    var overwrite = true
    var trashSourceAfterExport = UserDefaults.standard.bool(forKey: RemuxSettings.trashSourceKey)
    var lookup = true
    var trickplay = true
    var catalogArtwork = true
    var renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
    var renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
    var renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
    var hdr = HDRChoices()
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

    /// Intersect requested HDR changes with each track’s verified eligibility.
    func hdrJobs(for info: QueueInspection) -> [HDRStreamJob] {
        info.videoHdr.compactMap { video in
            let choices = hdrByStream[video.stream] ?? hdr
            let generate: String? = choices.dolbyVisionFromHDR10Plus && video.eligible.contains("dv-from-hdr10plus")
                ? "hdr10plus"
                : (choices.dolbyVisionFromHDR10 && video.eligible.contains("dv-from-hdr10") ? "hdr10" : nil)
            let stripDolbyVision = generate == nil && choices.removeDolbyVision && video.eligible.contains("strip-dv")
            let stripHDR10Plus = choices.removeHDR10Plus && video.eligible.contains("strip-hdr10plus")
            guard generate != nil || stripDolbyVision || stripHDR10Plus else { return nil }
            return HDRStreamJob(stream: video.stream, generate_dolby_vision: generate,
                                strip_dolby_vision: stripDolbyVision, strip_hdr10plus: stripHDR10Plus)
        }
    }

    /// Describe the HDR changes stored for this file, including retained formats.
    func hdrLabels(for info: QueueInspection) -> [String] {
        var labels: [String] = []
        for job in hdrJobs(for: info) {
            var parts: [String] = []
            if job.generate_dolby_vision == "hdr10plus" { parts.append("DV 8.1 from HDR10+") }
            if job.generate_dolby_vision == "hdr10" { parts.append("DV 8.1 from HDR10") }
            if job.strip_dolby_vision && job.strip_hdr10plus {
                parts.append("Remove Dolby Vision and HDR10+ (Keep HDR10 Base)")
            } else if job.strip_dolby_vision {
                parts.append(dolbyVisionRemovalLabel(for: info.videoHdr.filter { $0.stream == job.stream },
                                                    alsoRemovingHDR10Plus: false))
            } else if job.strip_hdr10plus {
                parts.append("Remove HDR10+ Metadata")
            }
            for part in parts where !labels.contains(part) { labels.append(part) }
        }
        return labels
    }

    /// Explain why a requested Dolby Vision generation will be skipped for this file.
    func skippedDolbyVisionNote(for info: QueueInspection) -> String? {
        let embeddedCEA = format == "MKV" && includeSubtitles && (cea608 || cea708)
            && info.capabilities.contains("mkv-cea-source")
        let skipped = info.videoHdr.compactMap { video -> String? in
            let choices = hdrByStream[video.stream] ?? hdr
            let requested = [
                (choices.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"),
                (choices.dolbyVisionFromHDR10, "dv-from-hdr10"),
            ].filter(\.0).map(\.1)
            guard !requested.isEmpty else { return nil }
            if requested.contains(where: video.eligible.contains) {
                return embeddedCEA ? "This MKV job uses embedded CEA captions." : nil
            }
            let reason = requested.compactMap { video.reasons[$0] }.first
            if reason == "Already Dolby Vision." { return "Dolby Vision already present." }
            return reason ?? "The source does not support the selected conversion."
        }
        guard !skipped.isEmpty else { return nil }
        let reasons = Set(skipped)
        let detail = reasons.count == 1 ? skipped[0] : "See the per-track options for details."
        let tracks = info.videoHdr.count > 1 ? " on \(skipped.count) video track(s)" : ""
        return "Add Dolby Vision skipped\(tracks). \(detail)"
    }

    /// Return the selected companion codecs supported by this container and source.
    func losslessCodecs(for capabilities: Set<String>) -> [String] {
        // MOV cannot hold FLAC; MKV and MP4 can.
        [(addALAC, "alac"), ((format == "MKV" || format == "MP4") && addFLAC, "flac")]
            .compactMap { enabled, codec in
                enabled && capabilities.contains("companion-" + codec) ? codec : nil
            }
    }
}

/// Lists the eligible lossless donors for one language and audio role.
private struct ALACSourceGroup: Decodable, Identifiable {
    struct Track: Decodable, Identifiable {
        let id: Int
        let label: String
    }

    let id: String
    let label: String
    let choices: [Track]
}


/// Optional start and end times typed for one Joining clip.
private struct TrimTarget: Identifiable {
    let id: UUID
}

/// A Start and an End typed or chosen for one section: one clip of the Joining list, or one file of the Remux list.
private struct ClipRange: Equatable {
    var start = ""
    var end = ""
    /// How this section is asked to start: "" for what Settings say, or "lead-in", "recompress" or "keyframe".
    var method = ""
}

/// One audio track of a Joining clip that can be, or by its name already is, treated as Auro-3D.
private struct AuroTrack: Decodable, Identifiable {
    /// The track number as the worker counts it, from 0.
    let index: Int
    let label: String
    /// A lossless track the user may choose.
    let selectable: Bool
    /// Recognised from its name, so protected whatever the user chooses.
    let named: Bool

    var id: Int { index }

    /// Ask the worker for a clip's tracks. Nil means they could not be read.
    static func read(_ source: URL, script: URL) async -> [AuroTrack]? {
        await Task.detached {
            let worker = Process()
            let pipe = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            worker.arguments = ["-B", "-X", "faulthandler", script.path, "--auro-tracks", source.path]
            var environment = ProcessInfo.processInfo.environment
            environment["MEEDYA_APP_VERSION"] = appVersion
            worker.environment = environment
            worker.standardOutput = pipe
            worker.standardError = FileHandle.nullDevice
            do {
                try worker.run()
            } catch {
                return nil
            }
            try? pipe.fileHandleForWriting.close()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            worker.waitUntilExit()
            guard worker.terminationStatus == 0 else { return nil }
            return try? JSONDecoder().decode([AuroTrack].self, from: data)
        }.value
    }
}

/// What examining one track's sound for Auro-3D found: "detected", "not found" or "not checked".
private struct AuroState: Decodable {
    let index: Int
    let state: String

    /// The worker that examines a file. Ending it also ends the media tool it is using.
    static func worker(_ source: URL, script: URL) -> (Process, Pipe) {
        let worker = Process()
        let pipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-X", "faulthandler", script.path, "--auro-detect", source.path]
        var environment = ProcessInfo.processInfo.environment
        environment["MEEDYA_APP_VERSION"] = appVersion
        worker.environment = environment
        worker.standardOutput = pipe
        worker.standardError = FileHandle.nullDevice
        return (worker, pipe)
    }

    /// Wait for a started worker. Nil means the file could not be examined.
    static func results(_ worker: Process, _ pipe: Pipe) async -> [Int: String]? {
        await Task.detached {
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            worker.waitUntilExit()
            guard worker.terminationStatus == 0,
                  let states = try? JSONDecoder().decode([AuroState].self, from: data) else { return nil }
            return Dictionary(states.map { ($0.index, $0.state) }, uniquingKeysWith: { first, _ in first })
        }.value
    }
}

/// The worker's comparison of the Joining clips.
private struct JoinCheck: Decodable {
    struct Option: Decodable {
        let reference: Int
        let title: String
        let summary: String
        let button: String
        let detail: String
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

        let clips: [String]
        let rows: [Row]
    }

    let ready: Bool
    let differences: [String]
    let options: [Option]
    let pairing: Pairing?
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

    let space: Space?
    let notices: [String]?
    /// Every detail the joined file would not keep, as items (D-113). Absent from an older worker, which sends only
    /// `notices`.
    let losses: Lenient<[LossItem]>?
    /// The other join formats that keep every detail of these clips. Absent from an older worker: nothing is said.
    let keepsAll: [String]?
    let information: [String]?
    let starts: [Start]?
    /// For each clip, the tracks the comparison detected as Auro-3D and those it could not check.
    let auroDetected: [[Int]]?
    let auroUnchecked: [[Int]]?
}

/// One radio button per audio choice, with an action button that names the selected one.
@MainActor
private final class ConversionPrompt: NSObject {
    let alert = NSAlert()
    private let choices: [JoinCheck.Option]
    private var radios: [NSButton] = []
    private var action = NSButton()

    var selected: JoinCheck.Option { choices[radios.firstIndex { $0.state == .on } ?? 0] }

    init(_ choices: [JoinCheck.Option]) {
        self.choices = choices
        super.init()
        let width: CGFloat = 460
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        for choice in choices {
            let radio = NSButton(radioButtonWithTitle: choice.title + (choice.recommended ? "  (Recommended)" : ""),
                                 target: self, action: #selector(choose))
            radio.font = .boldSystemFont(ofSize: NSFont.systemFontSize)
            radio.lineBreakMode = .byWordWrapping
            radio.cell?.wraps = true
            radio.widthAnchor.constraint(equalToConstant: width).isActive = true
            radios.append(radio)
            let text = NSTextField(wrappingLabelWithString: choice.summary + "\n" + choice.detail)
            text.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
            text.textColor = .secondaryLabelColor
            text.preferredMaxLayoutWidth = width - 22
            text.widthAnchor.constraint(equalToConstant: width - 22).isActive = true
            let indented = NSStackView(views: [text])
            indented.edgeInsets = NSEdgeInsets(top: 0, left: 22, bottom: 12, right: 0)
            // Radio buttons act as one group only when they share a superview.
            stack.addArrangedSubview(radio)
            stack.addArrangedSubview(indented)
        }
        stack.setFrameSize(stack.fittingSize)
        radios.first?.state = .on
        alert.messageText = "Choose how to join the audio"
        alert.informativeText = "The audio formats differ. Converting them changes no picture, and your original files "
            + "are not changed."
        alert.accessoryView = stack
        action = alert.addButton(withTitle: "")
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        choose()
    }

    @objc private func choose() {
        action.title = selected.button
        // Return approves only the least-loss choice.
        action.keyEquivalent = selected.recommended ? "\r" : ""
        alert.layout()
    }
}

/// One picture shape of a recording that changes shape, counted from 1 in order of first appearance.
private struct ShapeChoice: Decodable, Identifiable {
    let number: Int
    let name: String
    let times: String
    var id: Int { number }
}

/// One channel of a transport stream that holds several.
private struct ProgrammeChoice: Decodable, Identifiable {
    let number: Int
    let name: String
    var id: Int { number }
}

/// Decodes the worker’s safe options and blockers for a source file.
private struct QueueInspection: Decodable {
    let capabilities: Set<String>
    let formatErrors: [String: [String: String]]
    let container: String
    let tracks: [String]
    let alacSourceGroups: [ALACSourceGroup]?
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

    /// The details this file would not keep in a format. An older worker gives plain names, read as items.
    func lossItems(for format: String) -> [LossItem] {
        LossNotice.items(for: format, lossItems: lossItems?.value, detailLoss: detailLoss)
    }

    /// What the lossless companions of this file come to with these options, or nil when the worker gave no plan.
    func companionOutcomes(for options: QueueOptions) -> [CompanionOutcome]? {
        // MOV never gets a FLAC copy, but a file asked for one still shows the plan's reason, not "not available".
        let wantFLAC = options.losslessCodecs(for: capabilities).contains("flac")
            || (options.format == "MOV" && options.addFLAC && capabilities.contains("companion-flac"))
        let wantALAC = options.losslessCodecs(for: capabilities).contains("alac")
        return CompanionRows.outcomes(companionPlans?.value?[options.format], wantALAC: wantALAC, wantFLAC: wantFLAC,
                                      fallback: options.effectiveSpeakerFallback)
    }

    func copiesWhole(_ format: String) -> Bool {
        (appleCopy?.contains(format) ?? false) || (plainFormats?.contains(format) ?? false)
    }

    /// The output formats this file can have with these subtitle choices.
    func formats(for options: QueueOptions) -> [String] {
        MediaTypes.outputs.filter { format in
            var choice = options
            choice.format = format
            return formatErrors[format] != nil && blocker(for: choice) == nil
        }
    }

    /// Return the current container blocker, allowing subtitle retention to change eligibility.
    func blocker(for options: QueueOptions) -> String? {
        formatErrors[options.format]?[options.includeSubtitles ? "keep" : "omit"]
    }
}

/// Shows independent HDR operations and explains disabled choices.
private struct HDRToggles: View {
    @Binding var choices: HDRChoices
    let available: (String) -> Bool
    let reason: (String) -> String?
    let videos: [VideoHDRInspection]
    var showsApplicableChecksOnly = false

    /// Bind a toggle without carrying an inapplicable selection into the per-track display.
    private func checked(_ key: WritableKeyPath<HDRChoices, Bool>, _ action: String) -> Binding<Bool> {
        Binding(get: { choices[keyPath: key] && (!showsApplicableChecksOnly || available(action)) },
                set: { choices[keyPath: key] = $0 })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Toggle("Add Dolby Vision 8.1 from HDR10+", isOn: checked(\.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"))
                .disabled(!available("dv-from-hdr10plus"))
                .help(reason("dv-from-hdr10plus") ?? "Generate Dolby Vision Profile 8.1 metadata from HDR10+ and keep HDR10+. The video is not re-encoded. Needs dovi_tool and hdr10plus_tool.")
            Toggle("Add Dolby Vision 8.1 from HDR10", isOn: checked(\.dolbyVisionFromHDR10, "dv-from-hdr10"))
                .disabled(!available("dv-from-hdr10"))
                .help(reason("dv-from-hdr10") ?? "Generate Dolby Vision Profile 8.1 metadata from static HDR10 values. The video is not re-encoded. Needs dovi_tool.")
            Toggle(dolbyVisionRemovalLabel(for: videos, alsoRemovingHDR10Plus: choices.removeHDR10Plus),
                   isOn: checked(\.removeDolbyVision, "strip-dv"))
                .disabled(!available("strip-dv"))
                .help(reason("strip-dv") ?? "Keeps the HDR10 base and any HDR10+ metadata. To keep only the HDR10 base, also select Remove HDR10+ Metadata. Dolby Vision Profile 7 enhancement layers are discarded.")
            Toggle("Remove HDR10+ Metadata", isOn: checked(\.removeHDR10Plus, "strip-hdr10plus"))
                .disabled(!available("strip-hdr10plus"))
                .help(reason("strip-hdr10plus") ?? "Keeps the HDR10 base and any Dolby Vision metadata unless you also select Remove Dolby Vision.")
        }
    }
}

/// Shares the remux options between batch defaults and the per-file editor.
private struct QueueOptionControls: View {
    @Binding var options: QueueOptions
    let mediaTypes: Set<String>
    let sameFormat: Bool
    /// The formats the file or files in question can have.
    let formats: [String]
    /// The chosen format is a complete copy, so no track options apply.
    var copiesWhole = false
    var copyNote = ""
    var showsHDR = true
    var hdrVideos: [VideoHDRInspection] = []

    private var hdrUnavailableReason: String? {
        options.format == "MKV" && options.includeSubtitles && (options.cea608 || options.cea708)
            && ceaUnavailableReason == nil ? "HDR conversion can't be combined with embedded MKV CEA yet." : nil
    }

    private var hdrToolsMissing: Bool {
        (mediaTypes.contains("hdr-dv-from-hdr10plus")
            && !(mediaTypes.contains("tool-dovi_tool") && mediaTypes.contains("tool-hdr10plus_tool")))
            || (mediaTypes.contains("hdr-dv-from-hdr10") && !mediaTypes.contains("tool-dovi_tool"))
    }

    private var ceaUnavailableReason: String? {
        if !options.includeSubtitles { return "Turn on Keep Subtitles and Captions to add CEA." }
        if options.format == "MKV" {
            if mediaTypes.contains("mkv-cea-source") { return nil }
            if mediaTypes.contains("embedded-cea") {
                return "Embedded CEA was detected and stays with the copied video."
            }
            return "Embedded CEA needs one compatible H.264 or HEVC video track and text subtitles."
        }
        return mediaTypes.contains("cea-source") ? nil : "Adding separate CEA tracks needs an eligible subtitle track."
    }

    private var formatPicker: some View {
        HStack {
            Text("Format")
            Picker("Format", selection: $options.format) {
                // The current choice stays visible even when a file cannot have it, so the reason can be shown.
                ForEach(MediaTypes.outputs.filter { formats.contains($0) || $0 == options.format }, id: \.self) {
                    Text($0).tag($0)
                }
            }
            .labelsHidden()
            .pickerStyle(.segmented)
            .fixedSize()
            .help("Only formats that can hold these tracks without re-encoding are offered.")
        }
    }

    var body: some View {
        if copiesWhole {
            VStack(alignment: .leading, spacing: 5) {
                formatPicker
                Text(copyNote + " Renaming, subtitle, companion, HDR and sidecar options do not apply. The "
                     + "original file is always kept.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else if options.isAudio {
            VStack(alignment: .leading, spacing: 5) {
                formatPicker
                Text("The audio is copied without re-encoding, with its tags. The picture and tracks this format "
                     + "cannot hold are left out.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Text("The original file is always kept.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .toggleStyle(.checkbox)
        } else {
            videoControls
        }
    }

    private var videoControls: some View {
        HStack(alignment: .top, spacing: 24) {
            VStack(alignment: .leading, spacing: 5) {
                formatPicker
                Toggle("Rename Video Tracks", isOn: $options.renameVideo)
                    .help("Use resolution and detected HDR formats for video titles.")
                    .disabled(!mediaTypes.contains("video"))
                Toggle("Rename Audio Tracks", isOn: $options.renameAudio)
                    .help("Name main audio tracks by language, codec and layout. Keep contextual secondary titles.")
                    .disabled(!mediaTypes.contains("audio"))
                Toggle("Rename Subtitle and Caption Tracks", isOn: $options.renameSubtitles)
                    .help("Name subtitles and captions by language, codec and role.")
                    .disabled(!options.includeSubtitles || !mediaTypes.contains("subtitle"))
                Toggle("Keep Subtitles and Captions", isOn: $options.includeSubtitles)
                    .help("Copy supported subtitle and caption tracks, convert text for MP4 or MOV and retain bitmap sidecars. Captions embedded in copied video stay with the video.")
                    .disabled(!mediaTypes.contains("subtitle"))
                HStack(spacing: 12) {
                    Toggle(options.format == "MKV" ? "Embed CEA-608" : "Add CEA-608 Track", isOn: $options.cea608)
                    Toggle(options.format == "MKV" ? "Embed CEA-708" : "Add CEA-708 Track", isOn: $options.cea708)
                }
                .padding(.leading, 16)
                .disabled(ceaUnavailableReason != nil)
                .help(options.format == "MKV"
                      ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                      : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer.")
                if let note = ceaUnavailableReason ?? (options.format == "MKV"
                    ? "Up to 6 CEA-708 services and 2 CEA-608 channels. The full scan protects existing CEA." : nil) {
                    Text(note)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 16)
                }
                if showsHDR {
                    Text("Video HDR (copied video, no re-encode)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.top, 4)
                    HDRToggles(choices: $options.hdr,
                               available: { mediaTypes.contains("hdr-" + $0) },
                               reason: { _ in nil }, videos: hdrVideos)
                        .disabled(hdrUnavailableReason != nil)
                    if let note = hdrUnavailableReason {
                        Text(note).font(.caption).foregroundStyle(.secondary)
                    } else if hdrToolsMissing {
                        Text("dovi_tool and hdr10plus_tool are offered for install when a single job runs. Queued runs skip conversions whose tools are missing.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            VStack(alignment: .leading, spacing: 5) {
                Toggle("Add AAC Companions When Needed", isOn: $options.aac)
                    .help("Pick one compatible AAC source per language and audio role. Prefer more channels, then lossless. Original tracks are kept.")
                    .disabled(!mediaTypes.contains("audio"))
                Toggle("Allow AAC Parameter Changes", isOn: $options.audioChanges)
                    .help("Allow lower sample rate, reduced encoder input precision or speaker relabelling. Use Advanced to approve a downmix.")
                    .disabled(!options.aac || !mediaTypes.contains("audio"))
                    .padding(.leading, 16)
                Toggle("Add ALAC Companions", isOn: $options.addALAC)
                    .help("Add ALAC from eligible lossless audio and keep the original track.")
                    .disabled(!mediaTypes.contains("companion-alac"))
                if options.format == "MKV" || options.format == "MP4" {
                    Toggle("Add FLAC Companions", isOn: $options.addFLAC)
                        .help("Add FLAC from eligible lossless audio and keep the original track.")
                        .disabled(!mediaTypes.contains("companion-flac"))
                } else if options.format == "MOV" && mediaTypes.contains("companion-flac") {
                    Toggle("Add FLAC Companions", isOn: .constant(false))
                        .disabled(true)
                    Text("Not available in MOV: MOV cannot hold FLAC.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 16)
                }
                Toggle("Replace Same-Format Sources (Move Originals to Trash)", isOn: $options.overwrite)
                    .help("Verify same-container output before moving the original to Trash and saving under the original name.")
                    .disabled(!sameFormat)
                Toggle("Move Source to Trash After Export", isOn: $options.trashSourceAfterExport)
                    .help("For new copies, move the original to Trash only after the output and any sidecars are verified and saved.")
                Toggle("Save Tagged Media and Sidecars", isOn: $options.package)
                    .help("Embed native tags and save library files beside the output. MKV tagging requires MKVToolNix.")
                VStack(alignment: .leading, spacing: 5) {
                    Toggle("Look Up Catalog Metadata", isOn: $options.lookup)
                        .help("Search a provider and review its matches before applying one.")
                    Toggle("Download Catalog Artwork", isOn: $options.catalogArtwork)
                        .help("Download available artwork from the selected catalog match.")
                        .disabled(!options.lookup)
                    Toggle("Generate Jellyfin Trickplay", isOn: $options.trickplay)
                        .help("Create SDR JPEG previews for seeking in Jellyfin, including tone mapping compatible HDR video.")
                }
                .padding(.leading, 16)
                .disabled(!options.package)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .toggleStyle(.checkbox)
    }
}

/// Formats worker failures and keeps longer reports in a diagnostic log.
private enum WorkerDiagnostics {
    static let folder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/MacRemuxHelper", isDirectory: true)

    /// Distinguish a signal from a nonzero process exit when reporting a worker failure.
    static func termination(_ worker: Process) -> String {
        if worker.terminationReason == .uncaughtSignal {
            let number = worker.terminationStatus
            let name = strsignal(number).map { String(cString: $0) } ?? "Unknown signal"
            return "Worker terminated by signal \(number) (\(name))."
        }
        return "Worker exited with status \(worker.terminationStatus)."
    }

    /// Turn a platform error into a concise reason for the Run Log.
    static func reason(_ error: Error) -> String {
        let error = error as NSError
        return "\(error.domain) code \(error.code): \(error.localizedDescription)"
    }

    /// Record detailed worker output and return a short reference for the app transcript.
    static func record(_ operation: String, reason: String, output: String = "") -> String {
        let detail = "\(operation) failed. \(reason)"
        let captured = output.isEmpty ? "" : "\n\nRecent worker output:\n\(output.suffix(32_000))"
        let content = Data("\(Date()) \(appVersion) \(detail)\n\(captured)\n".utf8)
        let manager = FileManager.default
        let name = "worker-\(UUID().uuidString).log"
        for directory in [folder, manager.temporaryDirectory] {
            do {
                try manager.createDirectory(at: directory, withIntermediateDirectories: true,
                                            attributes: [.posixPermissions: 0o700])
                let file = directory.appendingPathComponent(name)
                if manager.createFile(atPath: file.path, contents: content,
                                      attributes: [.posixPermissions: 0o600]) {
                    return "\(detail)\nDiagnostic log: \(file.path)"
                }
            } catch {
                continue
            }
        }
        return "\(detail)\nCould not save a diagnostic log."
    }
}

/// What macOS allows for the Mac's sleep, restart and shut down, read without asking and read again whenever the app
/// becomes active, so that allowing it in System Settings takes effect without a restart (D-151).
@MainActor
final class AutomationModel: ObservableObject {
    static let shared = AutomationModel()
    /// Replaced by a test with its own answers.
    static var checker: () -> AutomationStatus = AutomationModel.liveStatus
    @Published private(set) var status = AutomationStatus.notDetermined
    private var observer: NSObjectProtocol?

    /// Ask macOS what it would do, with `askUserIfNeeded` false: the person is never prompted from here.
    nonisolated static func liveStatus() -> AutomationStatus {
        var address = AEAddressDesc()
        let identifier = "com.apple.systemevents"
        guard AECreateDesc(DescType(typeApplicationBundleID), identifier, identifier.utf8.count, &address) == noErr else {
            return .notDetermined
        }
        defer { AEDisposeDesc(&address) }
        let result = AEDeterminePermissionToAutomateTarget(&address, typeWildCard, typeWildCard, false)
        switch result {
        case noErr: return .granted
        case OSStatus(errAEEventNotPermitted): return .denied
        // Not asked yet, or System Events is not running yet: the choices stay, and the first use asks.
        default: return .notDetermined
        }
    }

    func refresh() { status = Self.checker() }

    /// Read again whenever the app becomes active.
    func start() {
        guard observer == nil else { return }
        refresh()
        observer = NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil,
                                                          queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
    }

    func stop() {
        if let observer { NotificationCenter.default.removeObserver(observer) }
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
    static let due = 2001

    /// True to go ahead. The countdown is a sheet on the main window, with a timer that ends only that sheet, so no other
    /// question can answer it and it can answer none. Only its own "now" button, or its own time running out, is go;
    /// Cancel, a closed window, a stop or any other answer is a cancel, and so is having no window to show it in.
    static func countdown(_ choice: CompletionChoice, announce: (String) -> Void) async -> CountdownEnding {
        guard gate.begin("countdown") else { return .busy }
        defer { gate.end("countdown") }
        // Bring the app back first (hidden with Cmd-H, or its window minimised), then look for a window.
        InstallAlerts.bringToFront()
        guard let window = CountdownWindow.find(
            appIsHidden: NSApp.isHidden, unhide: { NSApp.unhide(nil) }, windows: { NSApp.windows },
            isMinimised: { $0.isMiniaturized }, restore: { $0.deminiaturize(nil) },
            canShowSheet: { $0.isVisible && $0.canBecomeMain && $0.attachedSheet == nil }) else {
            return .noWindow
        }
        var counter = Countdown(choice: choice, now: ProcessInfo.processInfo.systemUptime)
        let alert = NSAlert()
        alert.messageText = "The Mac will \(choice.verb) unless you cancel"
        alert.informativeText = CompletionWords.countdown(choice, left: CompletionRules.seconds)
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\r"
        alert.addButton(withTitle: "\(choice.title) Now")
        announce(CompletionWords.countdown(choice, left: CompletionRules.seconds))
        speak(CompletionWords.countdown(choice, left: CompletionRules.seconds))
        var spoken = Set<Int>()
        var timer: Timer?
        defer { timer?.invalidate() }
        let response: Int = await withCheckedContinuation { continuation in
            let ticking = Timer(timeInterval: 1, repeats: true) { [weak window, weak alert] timer in
                MainActor.assumeIsolated {
                    counter.tick(now: ProcessInfo.processInfo.systemUptime)
                    guard let window, let alert else { timer.invalidate(); return }
                    switch counter.state {
                    case .counting(let left):
                        let words = CompletionWords.countdown(choice, left: left)
                        alert.informativeText = words
                        if [30, 10].contains(left), spoken.insert(left).inserted { speak(words) }
                    case .due:
                        timer.invalidate()
                        // Ends this alert's own sheet, and nothing else.
                        window.endSheet(alert.window, returnCode: NSApplication.ModalResponse(rawValue: due))
                    case .cancelled:
                        timer.invalidate()
                    }
                }
            }
            timer = ticking
            RunLoop.main.add(ticking, forMode: .common)
            alert.beginSheetModal(for: window) { continuation.resume(returning: $0.rawValue) }
        }
        timer?.invalidate()
        return CountdownEnding.ending(response: response, goResponses: [doNow, due])
    }

    private static func speak(_ text: String) {
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [
            .announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }

    /// Ask macOS, through System Events, which asks the other apps to save first. No password is asked for or used, no
    /// command-line shutdown is run, and no other app is forced to quit.
    static func perform(_ choice: CompletionChoice) -> SystemActionResult {
        let word: String
        switch choice {
        case .nothing: return .done
        case .sleep: word = "sleep"
        case .restart: word = "restart"
        case .shutDown: word = "shut down"
        }
        var problem: NSDictionary?
        _ = NSAppleScript(source: "tell application \"System Events\" to \(word)")?.executeAndReturnError(&problem)
        guard let problem else { return .done }
        let number = problem[NSAppleScript.errorNumber] as? Int
        // -1743 and -1744: not allowed to control System Events; -10004: a privilege violation.
        if number == -1743 || number == -1744 || number == -10004 { return .notAllowed }
        return .failed((problem[NSAppleScript.errorMessage] as? String) ?? "macOS gave no reason")
    }
}

/// A working folder an interrupted job left, as the worker describes it.
private struct Leftover: Decodable {
    let path: String
    let name: String
    let job: String
    let bytes: Int64
    let modified: Double
    let holds: String?

    var description: String {
        let size = ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
        let date = Date(timeIntervalSince1970: modified).formatted(date: .abbreviated, time: .shortened)
        return "\(name)\nIn \(URL(fileURLWithPath: path).deletingLastPathComponent().path)\n\(job) · \(size) · \(date)\n"
            + (holds.map { "It may hold \($0)." } ?? "What it holds is not known.")
    }
}

/// Where and under what name a job would be saved, and what stands in its way.
private struct PlannedOutput {
    let folder: URL
    let fileExtension: String
    let defaultStem: String
    let plan: OutputNamePlan
    let replaces: Bool
}

/// Keeps an immutable snapshot of a job’s arguments and destination reservation.
private struct QueuedRemux: Identifiable {
    let id = UUID()
    let source: URL
    let folder: URL
    let destinationKey: String
    let trashesSourceAfterExport: Bool
    let settingsSummary: String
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
    var name: String { source.lastPathComponent }
}

/// A job that stopped after its copy because a detail was not on the agreed list. Nothing was saved. The person
/// can look at the details and run it again without them (D-113).
private struct StoppedReview: Identifiable {
    let id = UUID()
    let job: QueuedRemux
    let items: [LossItem]
}

/// Tracks completed jobs and the current fraction across a queue run.
private struct QueueRunProgress {
    /// Includes waiting jobs in the overall fraction only for an explicit queue run.
    let includesWaitingJobs: Bool
    var completed = 0
    var currentFraction = 0.0

    /// Compute the aggregate progress with equal weight per job.
    func fraction(unfinished: Int) -> Double {
        let total = completed + unfinished
        return total == 0 ? 0 : (Double(completed) + currentFraction) / Double(total)
    }
}

/// Carries a read-only metadata snapshot and the source revision to validate edits against.
private struct MetadataDocument: Decodable, Identifiable {
    struct Choice: Decodable, Identifiable {
        let id: String
        let label: String
    }

    struct Field: Decodable, Identifiable {
        let id: String
        let label: String
        let value: String
        let multiline: Bool
        let choices: [Choice]?
    }

    struct TrackOption: Decodable, Identifiable {
        let id: String
        let label: String
        let kind: String
        let value: String
    }

    struct Track: Decodable, Identifiable {
        let id: String
        let label: String
        let title: String
        let codec: String
        let mediaKind: String
        let editable: Bool
        let options: [TrackOption]
    }

    var id: [UInt64] { revision }
    /// Identifies the inspected source so a stale draft cannot replace a different file.
    let revision: [UInt64]
    /// Reflects the worker’s file eligibility check before the user confirms replacement.
    let replaceAllowed: Bool
    /// Set for a file that is shown but not changed, such as a television recording; says why.
    let readOnlyReason: String?
    let kind: String
    let fields: [Field]
    let tracks: [Track]
}

/// Sends only the changed metadata and the confirmed publication choice to the worker.
private struct MetadataEdits: Encodable {
    let revision: [UInt64]
    let fields: [String: String]
    let tracks: [String: String]
    let trackProperties: [String: [String: String]]
    let destination: String?
    let replaceOriginal: Bool
}

/// Decodes stage-specific FFmpeg metrics without mixing them with the transcript.
private struct JobStatistics: Decodable {
    /// Labels the current worker phase independently from its progress fraction.
    let phase: String
    let fields: [String: String]

    /// Interprets FFmpeg’s speed as a multiple of real-time playback.
    var speed: Double? {
        guard let value = fields["speed"], value.hasSuffix("x") else { return nil }
        return Double(value.dropLast())
    }
    /// Reads the staged mux byte count when FFmpeg reports it.
    var outputBytes: Int64? { fields["total_size"].flatMap(Int64.init) }
    /// Converts FFmpeg’s reported timestamp from microseconds to seconds.
    var mediaSeconds: Int? {
        fields["out_time_us"].flatMap(Int.init).map { $0 / 1_000_000 }
    }
}

/// Which whole-file measurements the Properties tab makes. Remembered between launches.
private struct AnalysisChoices: Equatable {
    var scan = true
    var loudness = false
    var picture = false

    var stages: String {
        [(scan, "scan"), (loudness, "loudness"), (picture, "picture")].filter { $0.0 }.map { $0.1 }
            .joined(separator: ",")
    }

    static var saved: AnalysisChoices {
        let store = UserDefaults.standard
        return AnalysisChoices(scan: store.object(forKey: "propertiesScan") as? Bool ?? true,
                               loudness: store.bool(forKey: "propertiesLoudness"),
                               picture: store.bool(forKey: "propertiesPicture"))
    }

    func save() {
        UserDefaults.standard.set(scan, forKey: "propertiesScan")
        UserDefaults.standard.set(loudness, forKey: "propertiesLoudness")
        UserDefaults.standard.set(picture, forKey: "propertiesPicture")
    }
}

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
                if !workflow.pendingJobs.isEmpty {
                    pendingQueue(expanded: true)
                } else {
                    Text("No jobs waiting.").foregroundStyle(.secondary).padding(.horizontal, 16)
                }
                if !workflow.stoppedReviews.isEmpty { stoppedJobs }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 130, maxHeight: .infinity)
            .background(workflow.dropTargeted ? Color.accentColor.opacity(0.12) : Color.clear)
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Current Job").font(.headline)
                    if let job = workflow.activeJob, let started = workflow.jobStartedAt {
                        Text(job.name).fontWeight(.medium).textSelection(.enabled)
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
                    Text("Queue").tag(WorkflowTab.queue)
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
