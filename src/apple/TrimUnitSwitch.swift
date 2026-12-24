// The rule for switching "Trim by" between Time and Frame (issue #440, package P1).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rule. Nothing here draws a window or reads a setting: the inputs are plain values and the outputs are plain
// values, so tests/trim_unit_check.swift can run it with no window (built by tests/test_trim_unit_switch.py).
//
// Why it exists: the Remuxing tab and the Joining tab both write ONE shared unit. A trim section typed as 240 to 4800
// means frames in one unit and seconds in the other, so a section left in place across a switch would be read in the
// wrong unit and cut the wrong part. The original file is never at risk (a trim always writes a new file, D-156), but
// the output would be wrong with no warning. Standing rule (owner principles, issue #440): typed input is never
// discarded silently, so the person is asked first. Converting the numbers instead of clearing them is a later issue.

/// The rule, grouped in one type so both pickers and the restore of a stopped job use the same answers.
enum TrimUnitSwitch {
    /// What to do when the person picks a unit.
    enum Decision: Equatable {
        /// The same unit was picked again: change nothing.
        case nothing
        /// Nothing is typed in either tab, so the unit changes with nothing to lose.
        case switchNow
        /// Sections are typed: ask "Switch / Cancel" first.
        case askFirst
    }

    /// What to do with a stopped job's trim section when the job is put back.
    enum Restore: Equatable {
        /// The job had no section: nothing to put back.
        case noSection
        /// The job's unit is the current unit: put the section back as it was.
        case putBack
        /// The unit differs but nothing is typed, so the unit becomes the job's and the section is put back.
        case putBackInJobUnit
        /// The unit differs and other sections are typed: the section is left out and the Run Log says so.
        case leaveOut
    }

    /// The title of the confirmation.
    static let title = "Switch between Time and Frame?"
    /// The sentence of the confirmation. It says what happens to the person's typed sections.
    static let message = "This clears the trim sections you typed."
    /// The label of the button that goes ahead.
    static let switchButton = "Switch"
    /// The label of the button that keeps the unit and the sections.
    static let cancelButton = "Cancel"

    /// Decide what a pick of `requested` does, given the unit now in force and how many sections hold typed text.
    /// A section with both ends blank is "no trim" (D-011) and is not typed input, so only `typedSections` counts.
    static func decide(current: String, requested: String, typedSections: Int) -> Decision {
        // Same unit again: the picker reporting its own value is not a switch.
        if current == requested { return .nothing }
        // Typed text would change meaning: ask first. Otherwise switch with nothing to lose.
        return typedSections > 0 ? .askFirst : .switchNow
    }

    /// Decide how a stopped job's section comes back. A section is never read in a unit it was not typed in.
    static func restore(jobUnit: String, currentUnit: String, hasSection: Bool, typedSections: Int) -> Restore {
        // No section to put back.
        if !hasSection { return .noSection }
        // Same unit: as it was.
        if jobUnit == currentUnit { return .putBack }
        // Different unit and nothing typed: adopting the job's unit loses nothing. A job with no recorded unit
        // (jobUnit empty) is never adopted, because its unit is not known.
        if typedSections == 0 && !jobUnit.isEmpty { return .putBackInJobUnit }
        // Otherwise leave it out rather than guess.
        return .leaveOut
    }
}
