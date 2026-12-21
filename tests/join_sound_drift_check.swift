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
        print("DONE")
        exit(failures == 0 ? 0 : 1)
    }
}
