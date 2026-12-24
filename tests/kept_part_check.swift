// Fixed cases for the kept-part band and the Play the Join ranges (src/apple/KeptPart.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/KeptPart.swift and src/apple/ClipLengths.swift by tests/test_kept_part.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct KeptPartCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        /// Whether two numbers are the same to a millionth.
        func near(_ a: Double, _ b: Double) -> Bool { abs(a - b) < 1e-6 }

        // The band.
        check(KeptPart.band(length: nil, start: 1, end: 2) == nil && KeptPart.band(length: 0, start: nil, end: nil) == nil && KeptPart.band(length: .nan, start: nil, end: nil) == nil, "no band without a length")
        let whole = KeptPart.band(length: 120, start: nil, end: nil)!
        check(whole.isWhole && whole.startFraction == 0 && whole.endFraction == 1, "whole clip fractions")
        check(whole.words == "Keeping the whole clip, 2:00" && whole.voiceOverValue == "Keeping the whole clip, 2 minutes", "whole clip words")
        let part = KeptPart.band(length: 120, start: 10, end: 100)!
        check(!part.isWhole && near(part.startFraction, 10.0 / 120) && near(part.endFraction, 100.0 / 120), "part fractions")
        check(part.words == "Keeping 0:10 to 1:40 of 2:00", "part words: \(part.words)")
        check(part.voiceOverValue == "Keeping from 10 seconds to 1 minute 40 seconds, out of 2 minutes", "part voice: \(part.voiceOverValue)")
        let fromStart = KeptPart.band(length: 120, start: nil, end: 30)!
        check(fromStart.words == "Keeping the start to 0:30 of 2:00" && fromStart.startFraction == 0 && near(fromStart.endFraction, 0.25), "start to an end")
        check(fromStart.voiceOverValue == "Keeping from the start to 30 seconds, out of 2 minutes", "start to an end voice")
        let toEnd = KeptPart.band(length: 120, start: 60, end: nil)!
        check(toEnd.words == "Keeping 1:00 to the end of 2:00" && near(toEnd.startFraction, 0.5) && toEnd.endFraction == 1, "start to the end")
        check(toEnd.voiceOverValue == "Keeping from 1 minute to the end, out of 2 minutes", "start to the end voice")
        // An end beyond the clip and a start of zero are the whole clip.
        check(KeptPart.band(length: 120, start: 0, end: 9999)!.isWhole, "end beyond the clip is the whole clip")
        check(KeptPart.band(length: 120, start: -5, end: nil)!.isWhole, "negative start is the beginning")
        // Nothing kept.
        let none = KeptPart.band(length: 120, start: 50, end: 40)!
        check(!none.isWhole && none.startFraction == none.endFraction && none.words == "Nothing kept: the end is not after the start", "end before start keeps nothing")
        check(KeptPart.band(length: 120, start: 500, end: nil)!.words.hasPrefix("Nothing kept"), "a start past the end keeps nothing")
        // The words are never empty and never rely on colour alone: every band has words and a spoken value.
        for (s, e) in [(nil, nil), (10, 20), (nil, 5), (5, nil), (30, 10)] as [(Double?, Double?)] {
            let band = KeptPart.band(length: 60, start: s, end: e)!
            check(!band.words.isEmpty && !band.voiceOverValue.isEmpty, "words for \(String(describing: s)) \(String(describing: e))")
        }
        // Spoken times.
        check(KeptPart.spoken(0) == "0 seconds" && KeptPart.spoken(1) == "1 second" && KeptPart.spoken(61) == "1 minute 1 second", "spoken small")
        check(KeptPart.spoken(3723) == "1 hour 2 minutes 3 seconds" && KeptPart.spoken(7200) == "2 hours", "spoken hours")
        check(KeptPart.spoken(-4) == "0 seconds" && KeptPart.spoken(.nan) == "0 seconds", "spoken odd")

        // Play the Join.
        check(KeptPart.joinPreviews(clips: []).isEmpty && KeptPart.joinPreviews(clips: [PreviewClip(length: 60)]).isEmpty, "no join point for fewer than two clips")
        let two = KeptPart.joinPreviews(clips: [PreviewClip(length: 60), PreviewClip(length: 30)])
        check(two.count == 1 && two[0].point == 1, "one join point for two clips")
        check(two[0].before == PlayRange(clip: 0, from: 55, to: 60) && two[0].after == PlayRange(clip: 1, from: 0, to: 5), "last 5 s of A then first 5 s of B")
        check(two[0].isPlayable && two[0].before?.length == 5, "playable, 5 seconds")
        // Trims: the kept parts are used, not the whole clips.
        let trimmed = KeptPart.joinPreviews(clips: [PreviewClip(length: 60, keptStart: 10, keptEnd: 40), PreviewClip(length: 30, keptStart: 12, keptEnd: 25)])
        check(trimmed[0].before == PlayRange(clip: 0, from: 35, to: 40) && trimmed[0].after == PlayRange(clip: 1, from: 12, to: 17), "trimmed clips")
        // Short kept parts play whole.
        let short = KeptPart.joinPreviews(clips: [PreviewClip(length: 3), PreviewClip(length: 60, keptStart: 10, keptEnd: 12)])
        check(short[0].before == PlayRange(clip: 0, from: 0, to: 3) && short[0].after == PlayRange(clip: 1, from: 10, to: 12), "clips shorter than 5 s play whole")
        let shortTrim = KeptPart.joinPreviews(clips: [PreviewClip(length: 60, keptStart: 50, keptEnd: 53), PreviewClip(length: 60)])
        check(shortTrim[0].before == PlayRange(clip: 0, from: 50, to: 53), "a short kept part plays whole, not before its start")
        // Exactly 5 s.
        let five = KeptPart.joinPreviews(clips: [PreviewClip(length: 5), PreviewClip(length: 5)])
        check(five[0].before == PlayRange(clip: 0, from: 0, to: 5) && five[0].after == PlayRange(clip: 1, from: 0, to: 5), "exactly 5 s")
        // Three clips: two join points, the middle clip appears in both.
        let three = KeptPart.joinPreviews(clips: [PreviewClip(length: 20), PreviewClip(length: 20), PreviewClip(length: 20)])
        check(three.count == 2 && three[0].after?.clip == 1 && three[1].before?.clip == 1 && three[1].point == 2, "three clips")
        check(three[0].after == PlayRange(clip: 1, from: 0, to: 5) && three[1].before == PlayRange(clip: 1, from: 15, to: 20), "the middle clip's two stretches")
        // A clip that keeps nothing cannot be played.
        let empty = KeptPart.joinPreviews(clips: [PreviewClip(length: 20, keptStart: 10, keptEnd: 5), PreviewClip(length: 20)])
        check(empty[0].before == nil && empty[0].after != nil && !empty[0].isPlayable, "an empty kept part cannot be played")
        let bad = KeptPart.joinPreviews(clips: [PreviewClip(length: 0), PreviewClip(length: 20)])
        check(!bad[0].isPlayable, "a clip with no length cannot be played")
        // A different length of preview.
        check(KeptPart.joinPreviews(clips: [PreviewClip(length: 60), PreviewClip(length: 60)], seconds: 2)[0].before == PlayRange(clip: 0, from: 58, to: 60), "other seconds")
        // Words.
        check(KeptPart.previewNote == "Approximate: this is a preview of the join, not the finished file.", "preview note")
        check(KeptPart.previewTitle(point: 1, of: 1) == "Play the Join" && KeptPart.previewTitle(point: 2, of: 3) == "Play Join 2 of 3", "titles")
        check(KeptPart.previewSeconds == 5, "five seconds")
        let c = KeptPart.clamped(length: 10, start: -1, end: 99)
        check(c.start == 0 && c.end == 10, "clamped")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
