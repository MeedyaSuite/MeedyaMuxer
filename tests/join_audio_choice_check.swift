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
        check(JoinAudioChoice.title("majority").hasPrefix("Match the format of the longest clip"), "default title")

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

        // Per-track menus (D-487, D-494). One box per track from two differing tracks; one differing track keeps the whole-join box.
        check(!JoinAudioChoice.usesPerTrack(trackCount: 0), "an older worker lists no tracks: whole-join box")
        check(!JoinAudioChoice.usesPerTrack(trackCount: 1), "one differing track: whole-join box")
        check(JoinAudioChoice.usesPerTrack(trackCount: 2), "two differing tracks: one menu each")
        check(JoinAudioChoice.alacReference == -3, "ALAC is -3")
        // Pre-selection per track uses that track's own list: track A offers [clip 3, ALAC, FLAC, PCM] (worker recommends clip 3), track B [ALAC, FLAC, PCM].
        let trackA = [2, JoinAudioChoice.alacReference, JoinAudioChoice.flacReference, JoinAudioChoice.pcmReference]
        let trackB = [JoinAudioChoice.alacReference, JoinAudioChoice.flacReference, JoinAudioChoice.pcmReference]
        check(JoinAudioChoice.preselectedIndex(references: trackA, recommended: 0, setting: nil) == 0, "track A: the longest clip's format")
        check(JoinAudioChoice.preselectedIndex(references: trackB, recommended: 2, setting: nil) == 2, "track B: the worker's PCM")
        check(JoinAudioChoice.preselectedIndex(references: trackB, recommended: 2, setting: "flac") == 1, "track B: the flac setting")
        // Return approves only when every menu is on its recommended answer.
        check(JoinAudioChoice.returnApproves(selected: [0, 2], recommended: [0, 2]), "all recommended: Return approves")
        check(!JoinAudioChoice.returnApproves(selected: [0, 1], recommended: [0, 2]), "one menu changed: no Return")
        check(!JoinAudioChoice.returnApproves(selected: [0, 2], recommended: [0, nil]), "a menu with no recommendation: no Return")
        check(!JoinAudioChoice.returnApproves(selected: [], recommended: []), "no menus: no Return")
        check(!JoinAudioChoice.returnApproves(selected: [0], recommended: [0, 1]), "mismatched lists: no Return")
        // Losses for several chosen answers: the flat list is whole-join answers first, then each track's.
        let a1 = item("audio track 2: night-mode values (dynamic range) in clip 3", "c.mkv")
        let b1 = item("audio track 4: dialogue level in clip 3", "c.mkv")
        let b2 = item("audio track 4: dialogue level in clip 2", "b.mkv")
        let every = [own, a1, b1, b2]
        let flat = [[a1], [], [b1], [b2]]
        check(JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: [0, 2]).map(\.itemID) == [own.itemID, a1.itemID, b1.itemID],
              "two chosen answers add exactly their own losses")
        check(JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: [1, 3]).map(\.itemID) == [own.itemID, b2.itemID],
              "an answer with no losses adds none; the other adds its own only")
        check(JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: []).map(\.itemID) == [own.itemID], "no chosen answer adds none")
        check(JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: [9]).map(\.itemID) == [own.itemID], "an unknown position adds none")
        check(JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: [0]).map(\.itemID) == JoinAudioChoice.lossesToAgree(all: every, answers: flat, chosen: 0).map(\.itemID),
              "one chosen position gives what the one-answer form gives")
        // A detail listed by several answers is shown once, as the chosen answer lists it (its own heading), however many copies there are.
        var viaDTS = item("audio track 2: night-mode values (dynamic range) in clip 1", "a.mkv"); viaDTS.trackLabel = "DTS 5.1(side)"
        var viaAAC = viaDTS; viaAAC.trackLabel = "AAC 5.1"
        var viaAC3 = viaDTS; viaAC3.trackLabel = "AC3 5.1(side)"
        let copies = [own, viaDTS, viaAAC, viaAC3]
        let listed = JoinAudioChoice.lossesToAgree(all: copies, answers: [[viaDTS], [viaAAC], [viaAC3]], chosen: [1])
        check(listed.map(\.itemID) == [own.itemID, viaAAC.itemID], "repeated copies are listed once")
        check(listed.last?.trackLabel == "AAC 5.1", "the copy from the chosen answer's own list is shown")
        check(JoinAudioChoice.lossesToAgree(all: copies, answers: [[viaDTS], [viaAAC], [viaAC3]], chosen: [0, 1, 2]).count == 2,
              "three chosen answers sharing one detail list it once")
        check(JoinAudioChoice.lossesToAgree(all: copies, answers: [[viaDTS], [viaAAC], [viaAC3]], chosen: [2]).last?.trackLabel == "AC3 5.1(side)",
              "the heading names the answer chosen")
        check(JoinAudioChoice.lossesToAgree(all: [own, own], answers: [], chosen: 0).count == 1, "the join's own repeats are listed once")
        // The job field.
        check(JoinAudioChoice.jobAnswer(tracks: [(2, 2), (4, 2)], wholeReferences: [2, -1]) == .perTrack(["2": 2, "4": 2]), "two or more tracks: per-track field even when all chose the same offered answer (S4)")
        check(JoinAudioChoice.jobAnswer(tracks: [(2, 2)], wholeReferences: [2, -1]) == .whole(2), "one track, offered for the whole join: whole-join field")
        check(JoinAudioChoice.jobAnswer(tracks: [(2, -2), (4, -2)], wholeReferences: [2, -1]) == .perTrack(["2": -2, "4": -2]),
              "the same answer the whole box did not offer: per-track field")
        check(JoinAudioChoice.jobAnswer(tracks: [(2, 2), (4, -2)], wholeReferences: [2, -1, -2]) == .perTrack(["2": 2, "4": -2]),
              "different answers: per-track field with text keys")
        check(JoinAudioChoice.jobAnswer(tracks: [(3, -3), (5, -3)], wholeReferences: []) == .perTrack(["3": -3, "5": -3]), "no whole-join answers")
        // The menu label names the track.
        check(JoinAudioChoice.menuLabel(for: "Audio track 2 · English · 5.1") == "Convert audio track 2 · English · 5.1, to", "menu label")
        // The speaker question's matrix note (D-488).
        check(JoinAudioChoice.matrixNote([]) == nil, "no matrix tracks: no note")
        let note = JoinAudioChoice.matrixNote(["b.mkv, audio track 1: Dolby Surround / Pro Logic"]) ?? ""
        check(note.hasPrefix("Approximate surround upmix (not Dolby Pro Logic)"), "the D-488 label")
        check(note.contains("b.mkv, audio track 1: Dolby Surround / Pro Logic") && note.contains("estimates the centre, surround and bass"), "names the track and the estimate")
        check(note.contains("Keep Speakers plays them from the front speakers"), "says what Keep Speakers does")

        if failures > 0 { print("\(failures) check(s) failed"); exit(1) }
        print("DONE")
    }
}
