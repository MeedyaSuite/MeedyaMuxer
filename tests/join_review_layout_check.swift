// Fixed cases for the pairing part of the join review window (src/apple/JoinReviewLayout.swift): please check / looks right, side by side or
// stacked, short words, the card lines and the footer words. The owner's three Lion King clips are the main example. No window.
// Built by tests/test_join_review_layout.py; prints FAILED lines, then DONE.
// Copyright © 2026 MWBM Partners. All rights reserved.
import Foundation

@main
struct JoinReviewLayoutCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // The three clips of 1.2: clip 3 has four sound tracks (2 English DTS, 3 English, 4 Hebrew, 5 English mono) and five subtitle tracks
        // (6 English, 7 English, 8 Hebrew, 9 English, 10 Hebrew); clips 1 and 2 have one sound track (2) and no subtitles.
        let names = ["TB1_t02.mkv", "UB2_t04.mkv", "UB2_t103.mkv"]
        func audioCell(_ suggested: Int) -> ReviewCell { ReviewCell(suggested: suggested, choices: [ReviewChoice(index: -1, label: "Silence"),
            ReviewChoice(index: 1, label: "2 · eng · Dolby Digital 5.1")]) }
        let audio3 = [ReviewChoice(index: -1, label: "Silence"), ReviewChoice(index: 1, label: "2 · eng · DTS 5.1"), ReviewChoice(index: 2, label: "3 · eng · Dolby Digital 5.1"),
                      ReviewChoice(index: 3, label: "4 · heb · Dolby Digital 5.1"), ReviewChoice(index: 4, label: "5 · eng · Mono")]
        let subs3 = [ReviewChoice(index: -1, label: "Empty track"), ReviewChoice(index: 5, label: "6 · eng · dvd_subtitle"), ReviewChoice(index: 6, label: "7 · eng · dvd_subtitle"),
                     ReviewChoice(index: 7, label: "8 · heb · dvd_subtitle"), ReviewChoice(index: 8, label: "9 · eng · dvd_subtitle"), ReviewChoice(index: 9, label: "10 · heb · dvd_subtitle")]
        func emptyCell() -> ReviewCell { ReviewCell(suggested: -1, choices: [ReviewChoice(index: -1, label: "Empty track")]) }
        var rows: [ReviewRow] = []
        let audioTracks = [(1, "eng", "DTS 5.1"), (2, "eng", "Dolby Digital 5.1"), (3, "heb", "Dolby Digital 5.1"), (4, "eng", "Mono")]
        for (n, track) in audioTracks.enumerated() {
            rows.append(ReviewRow(id: n, type: "audio", outputNumber: n + 2, outputCount: 10, languageCode: track.1, detail: track.2, sourceClip: 2,
                                  sourceTrack: track.0 + 1, clipNames: names, cells: [audioCell(1), audioCell(1), ReviewCell(suggested: track.0, choices: audio3)]))
        }
        let subTracks = [(5, "eng"), (6, "eng"), (7, "heb"), (8, "eng"), (9, "heb")]
        for (n, track) in subTracks.enumerated() {
            rows.append(ReviewRow(id: 4 + n, type: "subtitle", outputNumber: 6 + n, outputCount: 10, languageCode: track.1, detail: "dvd_subtitle", sourceClip: 2,
                                  sourceTrack: track.0 + 1, clipNames: names, cells: [emptyCell(), emptyCell(), ReviewCell(suggested: track.0, choices: subs3)]))
        }
        let noPick: (Int, Int) -> Int? = { _, _ in nil }
        let allRecommended: (Int, Int) -> Bool = { _, _ in true }

        // Only the Hebrew sound row (the third) needs a look: the other eight are folded.
        let first = JoinReviewLayout.groups(rows: rows, picked: noPick, recommends: allRecommended, touched: [])
        check(first.pleaseCheck == [2], "only the Hebrew sound row needs a look: \(first.pleaseCheck)")
        check(first.looksRight == [0, 1, 3, 4, 5, 6, 7, 8], "the other eight look right: \(first.looksRight)")
        check(first.pleaseCheck.count + first.looksRight.count == rows.count, "every row is in exactly one group")
        check(Set(first.pleaseCheck).isDisjoint(with: Set(first.looksRight)), "no row is in both groups")

        // Its sentence names the clips and what they supply instead.
        let sentence = JoinReviewLayout.check(row: rows[2], picked: { _ in nil })
        check(sentence == "Clips 1 and 2 have no Hebrew sound, so their English sound is used.", "the check sentence: \(sentence)")
        check(JoinReviewLayout.check(row: rows[0], picked: { _ in nil }).isEmpty, "an English row needs no sentence")
        check(JoinReviewLayout.check(row: rows[6], picked: { _ in nil }).isEmpty, "a Hebrew subtitle row: clips with no subtitles are the ordinary answer")
        // A clip that is set to silence in a sound track is worth a look.
        check(JoinReviewLayout.check(row: rows[0], picked: { $0 == 0 ? -1 : nil }) == "Clip 1 plays silence here.", "silence is said")
        // A clip that has the language but is set to another.
        check(JoinReviewLayout.check(row: rows[2], picked: { $0 == 2 ? 1 : nil }).contains("Clip 3 uses a different language here, not Hebrew."), "a different language is said")

        // D-573: a film with English main sound and English commentary, and a trailer with one English track. The commentary row is "Please check"
        // because the trailer supplies its main sound there; the main row looks right.
        let film = [ReviewChoice(index: -1, label: "Silence"), ReviewChoice(index: 1, label: "2 · eng · Dolby Digital 5.1", roles: []),
                    ReviewChoice(index: 2, label: "3 · eng · Stereo · Commentary", roles: ["comment"])]
        let trailer = [ReviewChoice(index: -1, label: "Silence"), ReviewChoice(index: 1, label: "2 · eng · Dolby Digital 5.1", roles: [])]
        func twoClips(_ id: Int, _ roles: [String]?, _ filmPick: Int) -> ReviewRow {
            ReviewRow(id: id, type: "audio", outputNumber: id + 2, outputCount: 3, languageCode: "eng", detail: "", sourceClip: 0, sourceTrack: filmPick + 1, roles: roles,
                      clipNames: ["film.mkv", "trailer.mkv"],
                      cells: [ReviewCell(suggested: filmPick, choices: film), ReviewCell(suggested: 1, choices: trailer)])
        }
        let sameLanguage = [twoClips(0, [], 1), twoClips(1, ["comment"], 2)]
        let groupsRoles = JoinReviewLayout.groups(rows: sameLanguage, picked: noPick, recommends: allRecommended, touched: [])
        check(groupsRoles.pleaseCheck == [1] && groupsRoles.looksRight == [0], "same language, different role: \(groupsRoles)")
        check(JoinReviewLayout.check(row: sameLanguage[1], picked: { _ in nil }) == "Clip 2 uses English sound with a different purpose (none marked).",
              "the role sentence: \(JoinReviewLayout.check(row: sameLanguage[1], picked: { _ in nil }))")
        check(JoinReviewLayout.check(row: sameLanguage[0], picked: { _ in nil }).isEmpty, "the main row has no sentence")
        // A worker that does not send roles is judged on language alone, as before.
        let noRoles = [twoClips(0, nil, 1), twoClips(1, nil, 2)]
        check(JoinReviewLayout.groups(rows: noRoles, picked: noPick, recommends: allRecommended, touched: []).pleaseCheck.isEmpty, "no roles sent: language only")

        // A row the person changed stays in please-check, even when it now looks right.
        let touched = JoinReviewLayout.groups(rows: rows, picked: noPick, recommends: allRecommended, touched: [0])
        check(touched.pleaseCheck == [0, 2], "a changed row stays where it is: \(touched.pleaseCheck)")
        // A row where the worker recommends nothing needs a look.
        let nothing = JoinReviewLayout.groups(rows: rows, picked: noPick, recommends: { row, clip in !(row == 1 && clip == 2) }, touched: [])
        check(nothing.pleaseCheck == [1, 2], "no recommendation needs a look: \(nothing.pleaseCheck)")
        // Picking the Hebrew track in clip 3 changes nothing for the sentence about clips 1 and 2, and a picked English track in clip 3 adds a different-language note.
        let hebrewPicked = JoinReviewLayout.groups(rows: rows, picked: { row, clip in row == 2 && clip == 2 ? 3 : nil }, recommends: allRecommended, touched: [])
        check(hebrewPicked.pleaseCheck == [2], "the Hebrew row is still the one to look at")

        // The folded line.
        let summary = JoinReviewLayout.foldedSummary(rows: first.looksRight.map { rows[$0] }, picked: noPick)
        check(summary == "Sound: 3 tracks · Subtitles: 5 tracks, from clip 3 only", "folded line: \(summary)")
        check(JoinReviewLayout.foldedSummary(rows: [], picked: noPick) == "", "nothing folded, nothing said")

        // One clip track used in several rows is said in words.
        let notes = JoinReviewLayout.sharedNotes(rows: rows, row: rows[0], picked: noPick)
        check(notes == ["Clip 1 has one sound track, so it is used in all 4 sound tracks.", "Clip 2 has one sound track, so it is used in all 4 sound tracks."], "shared notes: \(notes)")
        check(JoinReviewLayout.sharedNotes(rows: rows, row: rows[4], picked: noPick).isEmpty, "no note for clips that supply nothing")

        // The card words.
        check(JoinReviewLayout.heading(rows[2]) == "Output track 4 of 10 · Sound · Hebrew", "heading: \(JoinReviewLayout.heading(rows[2]))")
        check(JoinReviewLayout.source(rows[2]) == "From clip 3, track 4 · Dolby Digital 5.1", "source line: \(JoinReviewLayout.source(rows[2]))")
        var marked = rows[0]
        marked.isDefault = true; marked.isForced = true; marked.title = "Director"; marked.subtitleCount = 1
        check(JoinReviewLayout.heading(marked) == "Output track 2 of 10 · Sound · English · default · forced · “Director” · 1 subtitle", "marks: \(JoinReviewLayout.heading(marked))")
        check(JoinReviewLayout.languageWords(code: "heb") == "Hebrew" && JoinReviewLayout.languageWords(code: "eng") == "English", "languages in full")
        check(JoinReviewLayout.languageWords(code: "xx-made-up") == "xx-made-up" && JoinReviewLayout.languageWords(code: "und") == "unknown language", "odd languages")
        check(JoinReviewLayout.languageWords(code: "heb", name: "Ivrit") == "Ivrit", "the worker's own name wins")
        check(JoinReviewLayout.shortWords(audio3[3]) == "Track 4 · Hebrew · Dolby Digital 5.1", "short words: \(JoinReviewLayout.shortWords(audio3[3]))")
        check(JoinReviewLayout.shortWords(ReviewChoice(index: 1, label: "2 · eng · DTS 5.1 · Commentary · hearing impaired")) == "Track 2 · English · DTS 5.1", "short words drop the title and roles")
        check(JoinReviewLayout.shortWords(audio3[0]) == "Silence", "silence stays silence")
        check(JoinReviewLayout.fullWords(ReviewChoice(index: 1, label: "2 · eng · DTS 5.1 · Commentary"), recommended: true) == "Track 2 · English · DTS 5.1 · Commentary (Recommended)", "full words")
        let spoken = JoinReviewLayout.spoken(rows[2], clip: 0, chosen: audio3[1], recommended: false)
        check(spoken.contains("Output track 4 of 10") && spoken.contains("Clip 1, TB1_t02.mkv") && spoken.contains("Track 2 · English"), "VoiceOver words: \(spoken)")
        check(JoinReviewLayout.clipList([1, 0]) == "Clips 1 and 2" && JoinReviewLayout.clipList([0, 1, 3]) == "Clips 1, 2 and 4" && JoinReviewLayout.clipList([2]) == "Clip 3", "clip lists")

        // Side by side when each clip gets 200 points; 2, 3, 4, 8 and 20 clips at 600, 900 and 1400 points.
        let expected: [(Int, CGFloat, Bool)] = [(2, 600, true), (3, 600, true), (4, 600, false), (8, 600, false), (20, 600, false),
                                                 (2, 900, true), (3, 900, true), (4, 900, true), (8, 900, false), (20, 900, false),
                                                 (2, 1400, true), (3, 1400, true), (4, 1400, true), (8, 1400, false), (20, 1400, false)]
        for (clips, width, side) in expected {
            check(JoinReviewLayout.sideBySide(clips: clips, width: width) == side, "\(clips) clips at \(width) points: side by side should be \(side)")
        }
        check(!JoinReviewLayout.sideBySide(clips: 0, width: 900), "no clips, nothing to lay out")

        // Long and right-to-left names do not break the words.
        var rtl = rows[0]; rtl.clipNames = ["סרט ארוך מאוד של שם קובץ.mkv", String(repeating: "x", count: 300) + ".mkv", "c.mkv"]
        check(JoinReviewLayout.spoken(rtl, clip: 0, chosen: nil, recommended: false).contains("סרט"), "a right-to-left name is kept in the spoken words")
        check(JoinReviewLayout.spoken(rtl, clip: 1, chosen: nil, recommended: false).count > 300, "a long name is kept whole for VoiceOver")
        check(JoinReviewLayout.spoken(rtl, clip: 9, chosen: nil, recommended: false).contains("clip 10"), "a clip without a name still has words")

        // Many clips: the grouping still puts every row in exactly one group.
        var wide = rows
        for index in wide.indices { wide[index].cells = Array(repeating: wide[index].cells[0], count: 20) }
        let many = JoinReviewLayout.groups(rows: wide, picked: noPick, recommends: allRecommended, touched: [])
        check(many.pleaseCheck.count + many.looksRight.count == wide.count, "20 clips: every row in one group")

        // The footer.
        check(JoinReviewLayout.tickWords(.lostDetails, count: 12) == "I agree 12 details will not be kept", "tick words")
        check(JoinReviewLayout.tickWords(.lostDetails, count: 1) == "I agree 1 detail will not be kept", "one detail")
        check(JoinReviewLayout.tickWords(.starts, count: 2) == "I agree these 2 clips will start earlier, at a keyframe", "starts words")
        check(JoinReviewLayout.whyJoinIsOff(missingTicks: 1) == "Tick the box to turn on Join." && JoinReviewLayout.whyJoinIsOff(missingTicks: 2) == "Tick each box to turn on Join.", "why Join is off")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
