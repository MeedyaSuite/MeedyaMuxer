// One place that answers "what does this option start as?": the app-wide Settings value, else the built-in value (D-518, D-519).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: QueueOptions takes its starting values from here, so Batch Defaults and every file's options start from the
// same answers. The keys are the ones Settings already wrote before this file existed, so nobody's saved choices are lost.
// Foundation: Bool and the SettingsStore protocol from SettingsStore.swift (https://developer.apple.com/documentation/foundation).
import Foundation

/// DVD picture subtitles saved into an MP4 or MOV: the one choice, its words, and the rule that picks the value (D-547, D-518).
/// Pure text and rules, so a test can run it with no window. The stored words are the engine's own (`dvdSubtitlesMP4` in a job).
enum DVDSubtitleChoice {
    /// The Settings key under which the app-wide choice is saved.
    static let key = "dvdSubtitlesMP4"
    /// Text subtitles only.
    static let text = "text"
    /// The original pictures only (MP4).
    static let keep = "keep"
    /// Both the original pictures and text subtitles: the owner's built-in default (D-547).
    static let both = "both"
    /// Every choice, in the order shown.
    static let all = [both, text, keep]
    /// The built-in default.
    static let standard = both

    /// The words for a stored value; an unknown value is returned as it is.
    /// - Parameter value: one of `all`.
    static func title(_ value: String) -> String {
        switch value {
        case text: return "Text only"
        case keep: return "Keep the pictures (MP4)"
        case both: return "Both (default)"
        default: return value
        }
    }

    /// What the Settings choice is called, wherever it is shown.
    static let label = "DVD subtitles in MP4"
    /// The line under the choice in Settings and the disc sheet (the full words are in OptionText.dvdSubtitles).
    static let summary = "MP4: text, the original pictures, or both. MOV always gets text, with the pictures as .idx and .sub files. "
        + "If text cannot be made, the disc is saved as MKV."

    /// The stored app-wide choice; a missing or unknown value is the built-in default.
    /// - Parameter store: where Settings are read from (a dictionary in a test).
    static func setting(_ store: SettingsStore = UserDefaults.standard) -> String {
        let stored = store.object(forKey: key) as? String ?? standard
        return all.contains(stored) ? stored : standard
    }

    /// The value a job carries, by the order in D-518: the file's or job's own choice, then the Settings choice, then the built-in default.
    /// - Parameters:
    ///   - own: this file's or job's own choice, or nil to follow Settings; an unknown value counts as nil.
    ///   - store: where Settings are read from.
    static func resolved(own: String?, store: SettingsStore = UserDefaults.standard) -> String {
        if let own, all.contains(own) { return own }
        return setting(store)
    }

    /// True when the choice matters for an output format: only MP4 (and M4V) use it; MOV is always text and MKV keeps the pictures anyway.
    static func appliesToFormat(_ format: String) -> Bool { ["mp4", "m4v"].contains(format.lowercased()) }

    /// True when one of a file's track lines (as the worker writes them, "3. subtitle · dvd_subtitle · eng") is a DVD picture subtitle.
    static func fileHasDVDPictures(trackLines: [String]) -> Bool {
        trackLines.contains { $0.contains("subtitle · dvd_subtitle") }
    }
}

/// The starting value of each option that has an app-wide setting. The per-file and Batch Defaults layers sit above these
/// (OptionResolver, D-518).
struct OptionDefaults {
    /// Settings key: keep subtitles and captions in new batches (built-in: on).
    static let keepSubtitlesKey = "keepSubtitlesByDefault"
    /// Settings key: also create CEA-608 closed captions (built-in: off).
    static let cea608Key = "createCEA608ByDefault"
    /// Settings key: also create CEA-708 closed captions (built-in: off).
    static let cea708Key = "createCEA708ByDefault"
    /// Settings key: rename video tracks (built-in: off).
    static let renameVideoKey = "renameVideoTitles"
    /// Settings key: rename main audio tracks (built-in: off).
    static let renameAudioKey = "renameAudioTitles"
    /// Settings key: rename subtitle and caption tracks (built-in: off).
    static let renameSubtitlesKey = "renameSubtitleTitles"
    /// Settings key: move the source to the Trash after a verified export (built-in: off).
    static let trashSourceKey = "trashSourceAfterExportByDefault"
    /// Settings key: a same-format result replaces its source, which goes to the Trash (built-in: OFF, D-519).
    static let replaceSameFormatKey = "replaceSameFormatByDefault"

    /// Settings key: measure every scene when adding Dolby Vision to an HDR10 video (built-in: off, D-552).
    static let measureEveryKey = "measureEveryScene"

    /// Where the settings are read from: the real preferences in the app, a dictionary in a test.
    let store: SettingsStore

    /// The defaults read from the app's own preferences.
    static var live: OptionDefaults { OptionDefaults(store: UserDefaults.standard) }

    /// One yes/no option: the Settings value when one was saved, else the built-in value.
    private func flag(_ key: String, builtIn: Bool) -> Bool {
        // A missing or wrongly typed value counts as "not saved", so the built-in value applies.
        OptionResolver.layered(file: nil, batch: nil, setting: store.object(forKey: key) as? Bool, builtIn: builtIn)
    }

    /// Keep subtitles and captions: on unless Settings says otherwise.
    var keepSubtitles: Bool { flag(Self.keepSubtitlesKey, builtIn: true) }
    /// Also create CEA-608 captions: off unless Settings says otherwise.
    var cea608: Bool { flag(Self.cea608Key, builtIn: false) }
    /// Also create CEA-708 captions: off unless Settings says otherwise.
    var cea708: Bool { flag(Self.cea708Key, builtIn: false) }
    /// Rename video tracks: off unless Settings says otherwise.
    var renameVideo: Bool { flag(Self.renameVideoKey, builtIn: false) }
    /// Rename audio tracks: off unless Settings says otherwise.
    var renameAudio: Bool { flag(Self.renameAudioKey, builtIn: false) }
    /// Rename subtitle tracks: off unless Settings says otherwise.
    var renameSubtitles: Bool { flag(Self.renameSubtitlesKey, builtIn: false) }
    /// Move the source to the Trash after export: off unless Settings says otherwise.
    var trashSource: Bool { flag(Self.trashSourceKey, builtIn: false) }
    /// Measure every scene when adding Dolby Vision to an HDR10 video: OFF unless Settings says otherwise (D-552). It takes about
    /// 20 minutes for a 2-hour 4K film; without it the quick route is used when the video carries its brightness figures.
    var measureEveryScene: Bool { flag(Self.measureEveryKey, builtIn: false) }
    /// What a DVD's picture subtitles become in an MP4: Settings, else both (D-547).
    var dvdSubtitles: String { DVDSubtitleChoice.setting(store) }
    /// Replace same-format sources (the old file goes to the Trash): OFF unless Settings says otherwise (D-519). Audio outputs
    /// never replace their original whatever this says (D-030).
    var replaceSameFormat: Bool { flag(Self.replaceSameFormatKey, builtIn: false) }
}
