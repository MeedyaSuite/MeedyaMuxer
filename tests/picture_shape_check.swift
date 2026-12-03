// Say what the picture shape setting means for stored values, so that a test can check its default and migration.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/TrimPlayer.swift by test_picture_shapes.py.
// "setting": one line for each of no stored value, the three choices and two unknown values.
// "worker": the value the worker is told for a few choices and shape counts.

import AppKit

@main
struct PictureShapeCheck {
    static func main() {
        if CommandLine.arguments[1] == "setting" {
            for stored in [nil, "longest", "first", "ask", "newest", ""] {
                print("\(stored ?? "none")\t\(PictureShapeChoice.setting(stored: stored))")
            }
        } else {
            for (choice, count) in [("longest", 2), ("first", 2), ("ask", 2), ("choose:2", 2), ("choose:3", 2),
                                    ("choose:0", 2), ("choose:x", 2)] {
                print("\(choice)\t\(count)\t\(PictureShapeChoice.forWorker(choice, shapes: count))")
            }
        }
    }
}
