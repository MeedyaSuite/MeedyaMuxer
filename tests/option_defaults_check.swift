// Fixed cases for the option defaults (src/apple/OptionDefaults.swift, D-518, D-519). An in-memory settings store stands in for
// the real preferences, so nothing is written to the Mac.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// A settings store held in a dictionary.
final class MemoryStore: SettingsStore {
    var values: [String: Any] = [:]
    func object(forKey key: String) -> Any? { values[key] }
    func set(_ value: Any?, forKey key: String) { values[key] = value }
    func removeObject(forKey key: String) { values[key] = nil }
}

@main
struct OptionDefaultsCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        let store = MemoryStore()
        let defaults = OptionDefaults(store: store)

        // 1. Nothing saved: the built-in values. Replacing originals is OFF (D-519).
        check(defaults.keepSubtitles, "subtitles are kept by default")
        check(!defaults.cea608 && !defaults.cea708, "captions are off by default")
        check(!defaults.renameVideo && !defaults.renameAudio && !defaults.renameSubtitles, "renaming is off by default")
        check(!defaults.trashSource, "moving the source to the Trash is off by default")
        check(!defaults.replaceSameFormat, "replacing same-format sources is off by default (D-519)")

        // 2. A saved Settings value beats the built-in one, using the keys Settings already wrote.
        store.set(true, forKey: "replaceSameFormatByDefault")
        check(defaults.replaceSameFormat, "Settings can turn replacing on")
        store.set(false, forKey: "keepSubtitlesByDefault")
        check(!defaults.keepSubtitles, "Settings can turn subtitles off")
        store.set(true, forKey: "trashSourceAfterExportByDefault")
        check(defaults.trashSource, "the existing trash key is still read")
        store.set(true, forKey: "renameVideoTitles")
        check(defaults.renameVideo, "the existing rename key is still read")

        // 3. A value of the wrong type counts as not saved.
        store.set("yes", forKey: "replaceSameFormatByDefault")
        check(!defaults.replaceSameFormat, "a wrongly typed value falls back to the built-in value")

        // 4. Removing the saved value goes back to the built-in one.
        store.removeObject(forKey: "keepSubtitlesByDefault")
        check(defaults.keepSubtitles, "forgetting the setting restores the built-in value")

        // 5. DVD picture subtitles in an MP4 (D-547, D-518): the job's own choice, then Settings, then both.
        check(DVDSubtitleChoice.standard == "both" && DVDSubtitleChoice.all == ["both", "text", "keep"], "the built-in choice is both")
        check(DVDSubtitleChoice.setting(store) == "both" && defaults.dvdSubtitles == "both", "nothing saved: both")
        store.set("text", forKey: "dvdSubtitlesMP4")
        check(defaults.dvdSubtitles == "text" && DVDSubtitleChoice.resolved(own: nil, store: store) == "text", "Settings beats the built-in value")
        check(DVDSubtitleChoice.resolved(own: "keep", store: store) == "keep", "the job's own choice beats Settings")
        check(DVDSubtitleChoice.resolved(own: "pictures", store: store) == "text", "an unknown own choice falls back to Settings")
        store.set("nonsense", forKey: "dvdSubtitlesMP4")
        check(DVDSubtitleChoice.setting(store) == "both", "an unknown stored value is the built-in value")
        store.set(7, forKey: "dvdSubtitlesMP4")
        check(DVDSubtitleChoice.setting(store) == "both", "a wrongly typed stored value is the built-in value")
        check(DVDSubtitleChoice.appliesToFormat("mp4") && DVDSubtitleChoice.appliesToFormat("M4V") && !DVDSubtitleChoice.appliesToFormat("mov") && !DVDSubtitleChoice.appliesToFormat("mkv"), "only MP4 has the choice")
        check(DVDSubtitleChoice.fileHasDVDPictures(trackLines: ["1. video · h264", "3. subtitle · dvd_subtitle · fra"]), "a DVD picture track is found")
        check(!DVDSubtitleChoice.fileHasDVDPictures(trackLines: ["3. subtitle · subrip · eng", "4. subtitle · hdmv_pgs_subtitle · eng"]), "other subtitles are not DVD pictures")
        check(DVDSubtitleChoice.title("both") == "Both (default)" && DVDSubtitleChoice.title("text") == "Text only" && DVDSubtitleChoice.title("keep") == "Keep the pictures (MP4)", "titles")

        if failures == 0 { print("OK") } else { print("\(failures) failed"); exit(1) }
    }
}
