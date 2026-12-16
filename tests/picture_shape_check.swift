// Say what the picture shape setting means for stored values, so that a test can check its default and migration.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/TrimPlayer.swift by test_picture_shapes.py.
// "setting": one line for each of no stored value, the three choices and two unknown values.
// "worker": the value the worker is told for a few choices and shape counts.

// Why Swift: PictureShapeChoice (src/apple/TrimPlayer.swift) is Swift code. This program only prints answers; the Python test
// (test_picture_shapes.py) holds the expected values, so a failure shows up there as a text difference, not here.
// "Shape" here means a differently sized picture stream inside one clip, which the player must pick between.
import AppKit  // AppKit is imported because TrimPlayer.swift depends on it; no window is created.

// Program entry point.
@main
/// Prints the picture-shape setting migration and the value handed to the worker; protects the default and the old-value migration.
struct PictureShapeCheck {
    /// Mode comes from argument 1: "setting" or "worker".
    static func main() {
        // Mode "setting": show how each possible stored preference value is interpreted.
        if CommandLine.arguments[1] == "setting" {
            // nil = never saved; then the three valid choices; then two unknown values (an old name and an empty string) that must migrate to the default.
            for stored in [nil, "longest", "first", "ask", "newest", ""] {
                // One line per input: the stored text (or "none"), a tab, and the resulting setting.
                print("\(stored ?? "none")\t\(PictureShapeChoice.setting(stored: stored))")
            }
        // Mode "worker": show the choice string the Python worker is given.
        } else {
            // Pairs of (UI choice, number of shapes found): the fixed choices, valid "choose:N" picks, and out-of-range or non-numeric picks that must fall back.
            for (choice, count) in [("longest", 2), ("first", 2), ("ask", 2), ("choose:2", 2), ("choose:3", 2),
                                    ("choose:0", 2), ("choose:x", 2)] {
                // One line per input: choice, shape count, and the worker value, tab separated.
                print("\(choice)\t\(count)\t\(PictureShapeChoice.forWorker(choice, shapes: count))")
            }
        }
    }
}
