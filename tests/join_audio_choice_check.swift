// Fixed cases for the join audio box's pre-selection and loss rules (src/apple/JoinAudioChoice.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinAudioChoice.swift and LossNotice.swift by tests/test_join_audio_choice.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinAudioChoiceCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        /// One loss item with a clip's file name, as the worker sends it.
        func item(_ id: String, _ file: String) -> LossItem { var made = LossItem(itemID: id); made.file = file; return made }

        // The setting: unknown or missing text is the default.
        check(JoinAudioChoice.setting(stored: nil) == "majority", "missing setting is majority")
        check(JoinAudioChoice.setting(stored: "dts") == "majority", "unknown setting is majority")
        check(JoinAudioChoice.setting(stored: "flac") == "flac", "flac kept")
        check(JoinAudioChoice.setting(stored: "pcm") == "pcm", "pcm kept")
        check(JoinAudioChoice.all == ["majority", "flac", "pcm"], "the three values")
        check(JoinAudioChoice.title("majority").hasPrefix("Match the format of most of the running time"), "default title")

        // Pre-selection: choices are [match clip 3, PCM, FLAC]; the worker recommends the first.
        let refs = [2, JoinAudioChoice.pcmReference, JoinAudioChoice.flacReference]
        check(JoinAudioChoice.preselectedIndex(references: refs, recommended: 0, setting: nil) == 0, "default selects the recommended")
        check(JoinAudioChoice.preselectedIndex(references: refs, recommended: 0, setting: "flac") == 2, "flac setting selects FLAC")
        check(JoinAudioChoice.preselectedIndex(references: refs, recommended: 0, setting: "pcm") == 1, "pcm setting selects PCM")
        // FLAC not offered (MP4 output): the recommended one is selected instead.
        check(JoinAudioChoice.preselectedIndex(references: [2, JoinAudioChoice.pcmReference], recommended: 1, setting: "flac") == 1,
              "flac wanted but not offered falls back to the recommended one")
        check(JoinAudioChoice.preselectedIndex(references: refs, recommended: nil, setting: "majority") == 0, "no recommendation selects the first")
        check(JoinAudioChoice.preselectedIndex(references: refs, recommended: 9, setting: nil) == 0, "an out-of-range recommendation selects the first")

        // The reasons: only "Not offered: " lines, prefix cut, repeats dropped, bullets and other lines ignored.
        let lines = ["• a.mkv: Dolby Digital 5.1 → DTS 5.1", "Not offered: DTS: the speaker layout 7.1 cannot be held.",
                     "Not offered: DTS: the speaker layout 7.1 cannot be held.", "Not offered: FLAC joins are for MKV only."]
        check(JoinAudioChoice.notOffered(from: lines) == ["DTS: the speaker layout 7.1 cannot be held.", "FLAC joins are for MKV only."],
              "not-offered lines")
        check(JoinAudioChoice.notOffered(from: []).isEmpty, "none")

        // Losses: the join's own, plus those of the chosen answer only. Ids repeat from clip to clip, so the file is part of the key.
        let own = item("chapters", "")
        let dtsNight = item("audio track 1: night-mode values (dynamic range) in clip 1", "a.mkv")
        let dtsLevel = item("audio track 1: downmix levels (centre -4.5 dB, surround -6 dB) in clip 1", "a.mkv")
        let pcmLevel = item("audio track 1: dialogue level in clip 1", "a.mkv")
        let all = [own, dtsNight, dtsLevel, pcmLevel]
        let answers = [[dtsNight, dtsLevel], [pcmLevel]]
        check(JoinAudioChoice.lossesToAgree(all: all, answers: answers, chosen: 0).map(\.itemID) == [own.itemID, dtsNight.itemID, dtsLevel.itemID],
              "the first answer adds only its own losses")
        check(JoinAudioChoice.lossesToAgree(all: all, answers: answers, chosen: 1).map(\.itemID) == [own.itemID, pcmLevel.itemID],
              "the second answer adds only its own losses")
        check(JoinAudioChoice.lossesToAgree(all: all, answers: answers, chosen: nil).map(\.itemID) == [own.itemID], "no conversion adds none")
        check(JoinAudioChoice.lossesToAgree(all: all, answers: [], chosen: 0).count == 4, "an older worker without per-answer lists keeps the whole list")
        check(JoinAudioChoice.lossesToAgree(all: all, answers: answers, chosen: 7).map(\.itemID) == [own.itemID], "an unknown choice adds none")
        // The same id in two clips is two items.
        let other = item(dtsNight.itemID, "b.mkv")
        check(JoinAudioChoice.lossesToAgree(all: all + [other], answers: answers, chosen: 0).count == 4, "same id, other clip, is not agreed")

        // Decoding the worker's option with its losses (shape as the worker sends it).
        let json = """
        {"reference":2,"title":"t","summary":"s","button":"b","detail":"d","recommended":true,
         "losses":[{"id":"audio track 1: night-mode values (dynamic range) in clip 1","file":"a.mkv"}]}
        """
        struct Probe: Decodable { let reference: Int; let losses: Lenient<[LossItem]>? }
        let probe = try? JSONDecoder().decode(Probe.self, from: Data(json.utf8))
        check(probe?.losses?.value?.first?.itemID.hasPrefix("audio track 1: night-mode") == true, "an option's losses decode")

        if failures > 0 { print("\(failures) check(s) failed"); exit(1) }
        print("DONE")
    }
}
