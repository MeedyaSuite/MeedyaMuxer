// Checks the Time/Frame switch rule (src/apple/TrimUnitSwitch.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/TrimUnitSwitch.swift by tests/test_trim_unit_switch.py. Prints "FAIL: ..." lines, then PASSED or FAILED;
// exits non-zero only when a check failed.
import Foundation // exit()

/// The check program.
@main
struct TrimUnitCheck {
    /// Runs every case and exits with the result.
    static func main() {
        // Count of failed checks.
        var failures = 0
        // Records one check.
        /// Records one check: prints a FAIL line and counts a failure when the two values differ.
        func expect<T: Equatable>(_ got: T, _ want: T, _ name: String) {
            // Print the failure with both values and count it.
            if got != want { print("FAIL: \(name): got \(got), wanted \(want)"); failures += 1 }
        }
        // Same unit picked again changes nothing, even with typed sections.
        expect(TrimUnitSwitch.decide(current: "time", requested: "time", typedSections: 3), .nothing, "same unit")
        // Nothing typed: switch at once.
        expect(TrimUnitSwitch.decide(current: "time", requested: "frames", typedSections: 0), .switchNow, "empty switch")
        // Typed in Remuxing or Joining (the count covers both): ask first, in both directions.
        expect(TrimUnitSwitch.decide(current: "frames", requested: "time", typedSections: 1), .askFirst, "typed ask frames to time")
        // Same as above in the other direction: frames to time.
        expect(TrimUnitSwitch.decide(current: "time", requested: "frames", typedSections: 2), .askFirst, "typed ask time to frames")
        // Restore: no section.
        expect(TrimUnitSwitch.restore(jobUnit: "time", currentUnit: "frames", hasSection: false, typedSections: 0), .noSection, "no section")
        // Restore: same unit.
        expect(TrimUnitSwitch.restore(jobUnit: "frames", currentUnit: "frames", hasSection: true, typedSections: 4), .putBack, "same unit restore")
        // Restore: other unit, nothing typed: the job's unit is adopted.
        expect(TrimUnitSwitch.restore(jobUnit: "frames", currentUnit: "time", hasSection: true, typedSections: 0), .putBackInJobUnit, "adopt unit")
        // Restore: other unit, sections typed: left out, never read in the wrong unit.
        expect(TrimUnitSwitch.restore(jobUnit: "frames", currentUnit: "time", hasSection: true, typedSections: 1), .leaveOut, "leave out")
        // Restore: a job with no recorded unit is never guessed.
        expect(TrimUnitSwitch.restore(jobUnit: "", currentUnit: "time", hasSection: true, typedSections: 0), .leaveOut, "unknown unit")
        // The wording the owner decided.
        expect(TrimUnitSwitch.message, "This clears the trim sections you typed.", "message")
        // The confirmation button label.
        expect(TrimUnitSwitch.switchButton, "Switch", "switch label")
        // The cancel button label.
        expect(TrimUnitSwitch.cancelButton, "Cancel", "cancel label")
        // One summary word the Python test looks for.
        print(failures == 0 ? "PASSED" : "FAILED")
        // Exit status 0 on success, 1 on any failure.
        exit(failures == 0 ? 0 : 1)
    }
}
