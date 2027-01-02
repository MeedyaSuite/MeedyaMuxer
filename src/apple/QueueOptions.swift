// Holds batch defaults, overrides and what is sent to the worker for one queued file.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// What one file changed for itself (OptionResolver, D-518).
typealias FileOverride = OptionOverride<QueueOptions>

/// Holds batch defaults or a file-specific override until a job is prepared.
struct QueueOptions {
    // Output format name as shown in the picker; MP4 is the default.
    var format = "MP4"
    /// True when the chosen format is one of the audio-only outputs.
    var isAudio: Bool { MediaTypes.audioOutputs.contains(format) }
    // Starts from the Settings default, then can be changed per batch or per file.
    var includeSubtitles = OptionDefaults.live.keepSubtitles
    // Starts ticked only if the Settings default asks for CEA-608 captions.
    var cea608 = OptionDefaults.live.cea608
    // Starts ticked only if the Settings default asks for CEA-708 captions.
    var cea708 = OptionDefaults.live.cea708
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
    /// The separate Eclipsa Audio (IAMF) copy: a separate file beside the output (D-309). Off until ticked.
    var iamf = false
    /// The Eclipsa Audio (IAMF) sound inside the movie as an extra track, last and never the default (D-309, #345). MP4 only.
    var iamfInMovie = false
    // Allow audio parameter changes at all; the rules in OptionRules may switch this off for a given file.
    var audioChanges = true
    // Build the full output package (sidecars, tags, artwork) rather than just the media file.
    var package = true
    // Replace an existing same-format output instead of choosing a new name. Off unless Settings turns it on (D-519).
    var overwrite = OptionDefaults.live.replaceSameFormat
    // Starts from the Settings default (off unless the user opted in).
    var trashSourceAfterExport = OptionDefaults.live.trashSource
    // Look up catalog metadata for the file.
    var lookup = true
    // Create trickplay (seek preview) images when there is moving video.
    var trickplay = true
    // Save artwork found by the catalog lookup.
    var catalogArtwork = true
    /// Look Up Music (MusicBrainz) for an audio export. Ticked by default; the tick is only there to turn it off (#391, D-246).
    var musicLookup = true
    // Rename the video track; starts from the Settings default.
    var renameVideo = OptionDefaults.live.renameVideo
    // Rename audio tracks; starts from the Settings default.
    var renameAudio = OptionDefaults.live.renameAudio
    // Rename subtitle tracks; starts from the Settings default.
    var renameSubtitles = OptionDefaults.live.renameSubtitles
    /// Measure every scene when adding Dolby Vision to an HDR10 video (D-552). Starts from Settings (off); a file may change it.
    var measureEveryScene = OptionDefaults.live.measureEveryScene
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
    /// What a DVD's picture subtitles become in an MP4: "both", "text" or "keep" (D-547). Nil follows the Settings choice (D-518).
    var dvdSubtitlesMP4: String? = nil
    /// What to do with uncompressed sound of 24 bits or more, for this file: "compress" (ALAC or FLAC) or "keep" (D-603). Nil follows the Settings choice (D-518).
    var deepPCM: String? = nil
    /// How surround sound is folded into fewer speakers, for this file: "surround" or "plain" (#793, D-630). Nil follows the Settings choice (D-518).
    var downmixStyle: String? = nil
    /// Which versions of a Dolby TrueHD track get lossless copies, for this file: "choose:" and the names (#812). Nil follows the Settings choice (D-518).
    var truehdVersions: String? = nil

    /// Every option a file can change for itself, one line each (OptionResolver, D-518). A new option added to this struct must be
    /// added here too, or a change made for one file is not remembered; tests/test_option_resolver.py checks the two lists agree.
    /// `audioChanges` comes after `aac` because switching AAC on also switches it on (see the observer on `aac`).
    static let fields: [OptionField<QueueOptions>] = [
        OptionField("format", \.format), OptionField("includeSubtitles", \.includeSubtitles),
        OptionField("cea608", \.cea608), OptionField("cea708", \.cea708), OptionField("aac", \.aac),
        OptionField("addALAC", \.addALAC), OptionField("addFLAC", \.addFLAC), OptionField("iamf", \.iamf),
        OptionField("iamfInMovie", \.iamfInMovie), OptionField("audioChanges", \.audioChanges),
        OptionField("package", \.package), OptionField("overwrite", \.overwrite),
        OptionField("trashSourceAfterExport", \.trashSourceAfterExport), OptionField("lookup", \.lookup),
        OptionField("trickplay", \.trickplay), OptionField("catalogArtwork", \.catalogArtwork),
        OptionField("musicLookup", \.musicLookup), OptionField("renameVideo", \.renameVideo),
        OptionField("renameAudio", \.renameAudio), OptionField("renameSubtitles", \.renameSubtitles),
        OptionField("hdr", \.hdr), OptionField("measureEveryScene", \.measureEveryScene), OptionField("hdrByStream", \.hdrByStream), OptionField("hdrAddScope", \.hdrAddScope),
        OptionField("reencodeByStream", \.reencodeByStream), OptionField("programmes", \.programmes),
        OptionField("pictureShape", \.pictureShape), OptionField("stereoscopic", \.stereoscopic),
        OptionField("speakerFallback", \.speakerFallback), OptionField("dvdSubtitlesMP4", \.dvdSubtitlesMP4),
        OptionField("deepPCM", \.deepPCM), OptionField("downmixStyle", \.downmixStyle),
        OptionField("truehdVersions", \.truehdVersions)
    ]

    /// Plain words for each option, by its field name: the "Custom" tooltip and the "Use for Other Files" sheet name changes with these.
    /// tests/test_option_resolver.py checks that every field has a label.
    static let optionLabels: [String: String] = [
        "format": "Output format", "includeSubtitles": "Keep subtitles", "cea608": "CEA-608 captions", "cea708": "CEA-708 captions",
        "aac": "AAC copies", "addALAC": "ALAC copy", "addFLAC": "FLAC copy", "iamf": "Eclipsa Audio (IAMF) copy",
        "iamfInMovie": "Eclipsa Audio inside the movie", "audioChanges": "Audio changes", "package": "Full output package",
        "overwrite": "Replace a same-format output", "trashSourceAfterExport": "Move the original to the Trash after export",
        "lookup": "Catalog lookup", "trickplay": "Trickplay images", "catalogArtwork": "Catalog artwork", "musicLookup": "Look Up Music",
        "renameVideo": "Rename the video track", "renameAudio": "Rename audio tracks", "renameSubtitles": "Rename subtitle tracks",
        "hdr": "HDR choices", "measureEveryScene": "Measure every scene", "hdrByStream": "HDR choices for single video tracks",
        "hdrAddScope": "Add Dolby Vision to", "reencodeByStream": "Sound re-encodes", "programmes": "Channels",
        "pictureShape": "Picture shape", "stereoscopic": "Stereoscopic", "speakerFallback": "Speaker fallback",
        "dvdSubtitlesMP4": "DVD subtitles in MP4", "deepPCM": "Large uncompressed sound", "downmixStyle": "Surround folded into fewer speakers",
        "truehdVersions": "Copies of the versions inside Dolby and DTS tracks"
    ]

    /// The options tied to one file's own tracks or channels, which "Use for Other Files" never copies (D-532): another file has other tracks.
    static let tiedToOwnTracks: Set<String> = ["hdrByStream", "reencodeByStream", "programmes"]

    /// True when this option, with the values being copied, is tied to the copied-from file and must not be copied (D-532).
    /// A picture shape of "choose:N" names one of that file's own shapes; "longest" and "first" mean the same for any file.
    static func isTiedToOwnTracks(_ name: String, _ values: QueueOptions) -> Bool {
        // The always-tied options.
        if tiedToOwnTracks.contains(name) { return true }
        // A specific numbered shape belongs to that one file.
        if name == "pictureShape", let shape = values.pictureShape, shape.hasPrefix("choose:") { return true }
        return false
    }

    /// The choice that applies: this file's own, or the setting.
    var effectiveSpeakerFallback: String { speakerFallback ?? SpeakerFallback.setting() }
    /// The choice for uncompressed sound of 24 bits or more that applies: this file's own, else the Settings choice, else the default (D-603, D-518).
    var effectiveDeepPCM: String { deepPCM ?? DeepPCMChoice.setting() }
    /// The downmix choice that applies: this file's own, else the Settings choice, else the surround mix (#793, D-630, D-518).
    var effectiveDownmixStyle: String { downmixStyle ?? DownmixStyle.setting() }
    /// The TrueHD versions that apply: this file's own ticks, else the Settings choice, else the fullest only (#812, D-518).
    var effectiveTrueHDVersions: [String] { TrueHDVersions.list(truehdVersions ?? TrueHDVersions.setting()) }
    /// The DVD subtitle choice that applies: this file's own, else the Settings choice, else both (D-547, D-518).
    var effectiveDVDSubtitles: String { DVDSubtitleChoice.resolved(own: dvdSubtitlesMP4) }

    /// The choices the pure option rules look at (OptionRules, #388), copied from the stored options. The stored options
    /// are never changed by the rules.
    func choice() -> OptionChoice {
        // Plain-value copy of the stored options: OptionRules is a pure function and never touches this struct.
        OptionChoice(format: format, keepSubtitles: includeSubtitles, cea608: cea608, cea708: cea708,
                     renameVideo: renameVideo, renameAudio: renameAudio, renameSubtitles: renameSubtitles,
                     aac: aac, audioChanges: audioChanges, addALAC: addALAC, addFLAC: addFLAC, iamf: iamf, iamfInMovie: iamfInMovie,
                     speakerFallback: effectiveSpeakerFallback, truehdVersions: effectiveTrueHDVersions, overwrite: overwrite,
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
        // Only ever switch a choice OFF (never on), so the didSet on `aac` cannot turn the small-changes AAC option back on.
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
            let plan = OptionRules.hdrPlan(facts: video.facts, choices: choices, measureEveryScene: measureEveryScene)
            // Nothing to do for this stream: return nil so compactMap leaves it out.
            guard !plan.isEmpty else { return nil }
            // One operation record for the worker, with the verified choices.
            return HDRStreamJob(stream: video.stream, generate_dolby_vision: plan.generate,
                                strip_dolby_vision: plan.stripDolbyVision, strip_hdr10plus: plan.stripHDR10Plus,
                                convert_dolby_vision_81: plan.convertTo81,
                                accept_fel_loss: (plan.convertTo81 || plan.stripDolbyVision) && plan.losesFullLayer && approvedFullLayer.contains(video.track),
                                add_hdr10plus: plan.addHDR10Plus)
        }
    }

    /// The loss rows for tracks whose full Dolby Vision second layer would be lost (changing 7 to 8.1, or removing Dolby Vision
    /// from a profile 7 film). Same gates as the job: none for audio, whole-file copies or MKV with caption extraction (#582).
    func fullLayerLosses(for info: QueueInspection) -> [LossItem] {
        let applied = effective(for: info)
        let cea = applied.includeSubtitles ? (applied.cea608 || applied.cea708) : false
        if applied.isAudio || info.copiesWhole(applied.format) || (applied.format == "MKV" && cea) { return [] }
        return info.videoHdr.compactMap { video in
            let plan = OptionRules.hdrPlan(facts: video.facts, choices: resolvedHDR(for: video, among: info.videoHdr), measureEveryScene: measureEveryScene)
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
            // Dolby Vision profile 8.1 built from the measured brightness of each scene (D-552).
            if job.generate_dolby_vision == "measured" { parts.append("DV 8.1 from measured scenes" + trackName) }
            // Dolby Vision profile 8.4 built from HLG (D-549).
            if job.generate_dolby_vision == "hlg" { parts.append("DV 8.4 from HLG" + trackName) }
            // HDR10+ made by measuring the picture (D-552).
            if job.add_hdr10plus { parts.append("Add HDR10+ (measured)" + trackName) }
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
                parts.append("Remove HDR10+")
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

    /// The note when Add HDR10+ is skipped for a Dolby Vision 7 film in this file, or nil.
    func skippedHDR10PlusNote(for info: QueueInspection) -> String? {
        // True when any video track's plan skipped the HDR10+ add for profile 7.
        let skipped = info.videoHdr.contains { video in
            OptionRules.hdrPlan(facts: video.facts, choices: resolvedHDR(for: video, among: info.videoHdr), measureEveryScene: measureEveryScene).hdr10PlusSkippedForProfile7
        }
        return skipped ? OptionRules.hdr10PlusSkippedForProfile7Note : nil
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
            // The Dolby Vision conversion asked for: the one add switch means this picture's own kind (D-549).
            let requested = choices.addDolbyVision ? [video.facts.addAction ?? "dv-from-hdr10"] : []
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

/// The yes/no Batch Defaults choices as a plain value, for remembering them between launches (D-525, OptionGroups.swift).
extension QueueOptions {
    /// Every yes/no choice by field name. `aac` comes before `audioChanges`, because switching AAC on also switches audio changes
    /// on (see the observer on `aac`) and the remembered audio-changes value must be applied last. tests/test_option_groups.py
    /// checks that the names here are the names of `fields` and that every heading's members are listed.
    static let flagPaths: [(name: String, path: WritableKeyPath<QueueOptions, Bool>)] = [
        ("includeSubtitles", \.includeSubtitles), ("cea608", \.cea608), ("cea708", \.cea708), ("aac", \.aac),
        ("audioChanges", \.audioChanges), ("addALAC", \.addALAC), ("addFLAC", \.addFLAC), ("iamf", \.iamf),
        ("iamfInMovie", \.iamfInMovie), ("package", \.package), ("overwrite", \.overwrite),
        ("trashSourceAfterExport", \.trashSourceAfterExport), ("lookup", \.lookup), ("trickplay", \.trickplay),
        ("catalogArtwork", \.catalogArtwork), ("musicLookup", \.musicLookup), ("renameVideo", \.renameVideo),
        ("renameAudio", \.renameAudio), ("renameSubtitles", \.renameSubtitles), ("measureEveryScene", \.measureEveryScene)
    ]

    /// These options as a BatchChoices value. An audio format is left out, because it is never carried to the next files.
    var batchChoices: BatchChoices {
        var choices = BatchChoices()
        for entry in Self.flagPaths { choices.flags[entry.name] = self[keyPath: entry.path] }
        choices.format = isAudio ? nil : format
        return choices
    }

    /// Puts remembered choices over these options. A choice that trashes or replaces originals is never applied, and a format is
    /// applied only when it is one of the video outputs.
    mutating func apply(_ choices: BatchChoices) {
        for entry in Self.flagPaths where !BatchMemory.neverRemembered.contains(entry.name) {
            if let value = choices.flags[entry.name] { self[keyPath: entry.path] = value }
        }
        if let kept = choices.format, MediaTypes.outputs.contains(kept), !MediaTypes.audioOutputs.contains(kept) { format = kept }
    }

    /// Brings every yes/no choice back to its current Settings value, then lays the person's remembered changes over them. Used
    /// when a fresh batch starts, so a Settings change made meanwhile reaches every choice the person never changed (D-518).
    mutating func refreshFromSettings(memory: BatchMemory = .live) {
        // Settings and built-in values for every yes/no choice.
        let fresh = QueueOptions()
        for entry in Self.flagPaths { self[keyPath: entry.path] = fresh[keyPath: entry.path] }
        // The person's own changes on top.
        if let remembered = memory.startingChoices() { apply(remembered) }
    }

    /// The options a new session starts with: Settings and built-in values, with the remembered choices over them (D-518, D-525).
    /// Replacing and trashing originals always start from their Settings values.
    static func startingBatch(memory: BatchMemory = .live) -> QueueOptions {
        var options = QueueOptions()
        if let remembered = memory.startingChoices() { options.apply(remembered) }
        return options
    }

    /// The options Reset returns to: My Defaults over Settings and built-in values; last time's choices are forgotten.
    static func resetBatch(memory: BatchMemory = .live) -> QueueOptions {
        var options = QueueOptions()
        if let mine = memory.reset() { options.apply(mine) }
        return options
    }
}
