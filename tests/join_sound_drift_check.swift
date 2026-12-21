// Fixed cases for the sound drift limit Setting's reading rules (src/apple/JoinSoundDrift.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinSoundDrift.swift by tests/test_join_mp4_drift.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinSoundDriftCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // The key, default and cap.
        check(JoinSoundDrift.key == "join.mp4SoundDriftLimitMs", "the key")
        check(JoinSoundDrift.defaultLimit == 20, "default 20")
        check(JoinSoundDrift.hardCap == 100, "cap 100")
        // Typed text.
        check(JoinSoundDrift.parse("0") == 0, "0 is off")
        check(JoinSoundDrift.parse("1") == 1, "1")
        check(JoinSoundDrift.parse("20") == 20, "20")
        check(JoinSoundDrift.parse(" 45 ") == 45, "spaces ignored")
        check(JoinSoundDrift.parse("100") == 100, "100 is allowed")
        check(JoinSoundDrift.parse("101") == 100, "101 is lowered to 100")
        check(JoinSoundDrift.parse("99999999999999999999999") == 100, "a huge number is lowered to 100")
        check(JoinSoundDrift.parse("") == 20, "empty reads as 20")
        check(JoinSoundDrift.parse("abc") == 20, "non-numeric reads as 20")
        check(JoinSoundDrift.parse("-5") == 20, "negative reads as 20")
        check(JoinSoundDrift.parse("12.5") == 20, "a fraction reads as 20")
        // Typing (D-497 review): what is typed stays as typed, and is made usable only on commit.
        check(JoinSoundDrift.typing("") == "", "an emptied field stays empty while typing")
        check(JoinSoundDrift.typing("5") == "5", "typing 5 into an emptied field gives 5, not 205")
        check(JoinSoundDrift.typing("5a-") == "5a-", "what is typed stays exactly as typed (nothing silently dropped)")
        check(JoinSoundDrift.typing("12.5") == "12.5" && JoinSoundDrift.typing("-5") == "-5", "12.5 and -5 are not turned into 125 and 5 while typing")
        check(JoinSoundDrift.typing("123456789") == "12345678", "at most eight characters")
        // Whole milliseconds only (review S-settings): a fraction, a minus or letters are invalid and keep the saved value.
        check(JoinSoundDrift.entry("12.5") == .notWhole && JoinSoundDrift.entry("-5") == .notWhole && JoinSoundDrift.entry("5a") == .notWhole, "not whole numbers")
        check(JoinSoundDrift.entry("") == .empty && JoinSoundDrift.entry("  ") == .empty, "empty")
        check(JoinSoundDrift.entry("7") == .value(7) && JoinSoundDrift.entry(" 42 ") == .value(42) && JoinSoundDrift.entry("500") == .value(100), "valid whole numbers, lowered to the cap")
        check(JoinSoundDrift.commit("12.5", previous: 30).limit == 30 && JoinSoundDrift.commit("12.5", previous: 30).shown == "30" && JoinSoundDrift.commit("12.5", previous: 30).notWhole,
              "12.5 keeps the saved 30 (not 125, not 12)")
        check(JoinSoundDrift.commit("-5", previous: 30).limit == 30 && JoinSoundDrift.commit("-5", previous: 30).notWhole, "-5 keeps the saved 30 (not 5)")
        check(JoinSoundDrift.commit("45", previous: 30).limit == 45 && !JoinSoundDrift.commit("45", previous: 30).notWhole, "a valid number is saved")
        check(JoinSoundDrift.wholeOnlyNote == "Whole milliseconds only, 0 to 100", "the note under the field")
        // The worker's drift question (S2/S3): only this run's token counts.
        let line = "MEEDYA_DRIFT_AGREEMENT=tok:[{\"id\":\"sound drift: track 1 (English, Dolby Digital): 16 ms in clip 2\",\"text\":\"t\",\"ms\":16,\"track\":1,\"clip\":2,\"words\":\"w\"}]"
        check(JoinSoundDrift.parseAgreement(line, token: "tok")?.first?.ms == 16, "the worker's drift question is read")
        check(JoinSoundDrift.parseAgreement(line, token: "other") == nil && JoinSoundDrift.parseAgreement(line, token: "") == nil, "a wrong or empty token is not the worker's")
        check(JoinSoundDrift.parseAgreement("MEEDYA_DRIFT_AGREEMENT=tok:[]", token: "tok") == nil && JoinSoundDrift.parseAgreement("MEEDYA_DRIFT_AGREEMENT=tok:oops", token: "tok") == nil, "empty or broken lists are ignored")
        check(JoinSoundDrift.commit("5").limit == 5 && JoinSoundDrift.commit("5").shown == "5", "commit 5")
        check(JoinSoundDrift.commit("").limit == 20 && JoinSoundDrift.commit("").shown == "20", "an empty field reads as 20 only on commit")
        check(JoinSoundDrift.commit("250").limit == 100 && JoinSoundDrift.commit("250").shown == "100", "commit lowers above the cap")
        check(JoinSoundDrift.wasClamped("101") && !JoinSoundDrift.wasClamped("100") && !JoinSoundDrift.wasClamped("x"), "clamped only above 100")
        // Stored values.
        check(JoinSoundDrift.limit(stored: nil) == 20, "nothing stored is 20")
        check(JoinSoundDrift.limit(stored: 0) == 0, "stored 0")
        check(JoinSoundDrift.limit(stored: 60) == 60, "stored 60")
        check(JoinSoundDrift.limit(stored: 500) == 100, "stored above the cap is the cap")
        check(JoinSoundDrift.limit(stored: -3) == 20, "stored negative is 20")
        // Words.
        check(JoinSoundDrift.status(20) == "20 ms. Highest allowed: 100 ms.", "status of 20")
        check(JoinSoundDrift.status(46).contains("likely to be noticeable") && !JoinSoundDrift.status(45).contains("noticeable"), "noticeable above 45")
        check(JoinSoundDrift.status(0).hasPrefix("Off"), "status of 0")
        check(JoinSoundDrift.note.contains("from about 45 ms") && JoinSoundDrift.note.contains("likely to be noticeable"), "the note")
        // What to do above the limit (D-497).
        check(JoinSoundDrift.overKey == "join.mp4OverLimit", "the choice key")
        check(JoinSoundDrift.defaultOverLimit == "ask", "the choice defaults to ask")
        check(JoinSoundDrift.overChoices == ["refuse", "ask", "keep"], "the three choices")
        check(JoinSoundDrift.overLimit(stored: nil) == "ask", "nothing stored asks")
        check(JoinSoundDrift.overLimit(stored: "keep") == "keep" && JoinSoundDrift.overLimit(stored: "refuse") == "refuse", "stored choices are kept")
        check(JoinSoundDrift.overLimit(stored: "Keep") == "ask" && JoinSoundDrift.overLimit(stored: "") == "ask", "anything else asks")
        check(JoinSoundDrift.overTitle("ask").hasPrefix("Ask each time") && JoinSoundDrift.overTitle("keep") == "Keep with a warning" && JoinSoundDrift.overTitle("refuse") == "Refuse", "the titles")
                let item = JoinSoundDrift.Item(id: "sound drift: track 3 (German, Dolby Digital): 11 ms in clip 2", text: "The German, Dolby Digital sound of clip 2 may be up to 11 ms early after the join (your limit is 5 ms)", ms: 11)
        check(JoinSoundDrift.itemsToAgree(mode: "ask", offered: [item]) == [item], "ask agrees to every figure")
        check(JoinSoundDrift.itemsToAgree(mode: "keep", offered: [item]).isEmpty && JoinSoundDrift.itemsToAgree(mode: "refuse", offered: [item]).isEmpty, "keep and refuse ask nothing")
        check(JoinSoundDrift.itemsToAgree(mode: "ask", offered: []).isEmpty, "nothing to agree to")
        check(JoinSoundDrift.warningLines(mode: "keep", offered: [item]).count == 1 && JoinSoundDrift.warningLines(mode: "keep", offered: [item])[0].contains("up to 11 ms early"), "keep warns with the figure")
        check(JoinSoundDrift.warningLines(mode: "ask", offered: [item]).isEmpty, "ask does not warn")
        check(JoinSoundDrift.agreedIds([item]) == [item.id], "the id is what is sent back")
        check(JoinSoundDrift.agreementText([item]).contains("up to 11 ms early") && JoinSoundDrift.agreementText([item]).contains("Join anyway"), "the agreement text")
        let decoded = try? JSONDecoder().decode(JoinSoundDrift.Offer.self, from: Data("{\"mode\":\"ask\",\"limit\":5,\"items\":[{\"id\":\"x\",\"text\":\"t\",\"ms\":11,\"track\":3}]}".utf8))
        check(decoded?.items.first?.ms == 11 && decoded?.limit == 5 && decoded?.mode == "ask", "the offer is read from the worker's JSON")
        check(JoinSoundDrift.earlyCap == 60, "early cap 60")
        check(JoinSoundDrift.note.contains("Early sound (before its picture) is also capped at 60 ms"), "the note names the early cap")
        check(JoinSoundDrift.overNote.contains("more than 60 ms early or more than 100 ms late"), "the choice note names both caps")
        // Typing and saving (issue #671): nothing is saved while typing; "12.5" never leaves "12" saved, a whole number is saved by commit only.
        check(!JoinSoundDrift.savesWhileTyping, "nothing is saved per keystroke")
        check(JoinSoundDrift.commit("12.5", previous: 30).limit == 30, "12.5 saves nothing, so the saved limit is not 12")
        // A queued join with a drift question is held for review; a watched one asks at once (D-498).
        let held = JoinSoundDrift.Item(id: "x", text: "t", ms: 11)
        check(JoinSoundDrift.holdsForReview(queued: true, offered: [held]), "a queued join is held for review")
        check(!JoinSoundDrift.holdsForReview(queued: false, offered: [held]), "a watched join asks at once")
        check(!JoinSoundDrift.holdsForReview(queued: true, offered: []), "nothing to ask, nothing held")
        check(JoinSoundDrift.heldNote.contains("Nothing was saved") && JoinSoundDrift.heldNote.contains("join anyway"), "the held note")
        let again = try? JSONDecoder().decode([JoinSoundDrift.Item].self, from: JSONEncoder().encode([held]))
        check(again == [held], "held figures survive saving and reading back")
        print("DONE")
        exit(failures == 0 ? 0 : 1)
    }
}
