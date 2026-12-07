// Reading text that another program printed: UTF-8 in, and nothing silently lost or mangled (#351).
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: PropertiesReading.swift runs MediaInfo (a separate program) to fill the Properties window and uses this enum
// twice: environment() to start the program with a UTF-8 language setting, and text() to turn the bytes it printed into
// a String that is safe to show. tests/worker_text_check.swift (run by tests/test_worker_text.py) checks both rules, including
// a real MediaInfo run. Process (how a child program is started with an environment) is documented at
// https://developer.apple.com/documentation/foundation/process ; the Unicode character rules used below have no entry in
// docs/code-reference-links.md.

// Foundation: ProcessInfo, Data and String.
import Foundation

/// A program started from a Finder-opened app has no language setting. MediaInfo then prints every character outside
/// ASCII in the old single-byte code, so a bullet becomes "?" and a middle dot or an accented letter becomes one
/// byte that is not valid UTF-8, which the window showed as a replacement box. Asking for a UTF-8 locale fixes the
/// cause; the reader below handles whatever still arrives.
enum WorkerText {
    /// Build the environment for a child program. Input: the starting environment (default: this app's own). Output: a copy of it
    /// in which LC_ALL and LANG are both en_US.UTF-8. LC_ALL overrides every other locale variable, so setting both makes sure
    /// the program prints UTF-8 even if the app was started by Finder with no language at all. Side effects: none.
    /// The environment to start a text-printing tool with: the current one, with a UTF-8 language setting.
    static func environment(_ base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        // A copy to change (dictionaries are values, so the caller's own is untouched).
        var found = base
        // LC_ALL wins over every other locale setting; UTF-8 output is what text() expects.
        found["LC_ALL"] = "en_US.UTF-8"
        // LANG is the fallback some programs read instead.
        found["LANG"] = "en_US.UTF-8"
        // Return the changed copy, ready to assign to Process.environment.
        return found
    }

    /// Whether a character is shown as a visible <U+XXXX> marker. Hidden: C0 controls except tab, line feed and carriage return
    /// (0x00-0x1F), DEL and the C1 controls (0x7F-0x9F), line and paragraph separators (U+2028, U+2029), bidirectional
    /// embedding and override marks (U+202A-U+202E), bidirectional isolates (U+2066-U+2069) and the byte-order mark (U+FEFF).
    /// The point is that file names or tags cannot hide text or reverse how the line is drawn. NOTE: the zero-width space
    /// (U+200B), the left-to-right and right-to-left marks (U+200E, U+200F) and the word joiner (U+2060) are not in the list.
    /// Characters that are invisible or change how the text around them is drawn, shown as <U+XXXX> so that they can
    /// be seen. Tab, line feed and carriage return are text layout, and joiners inside emoji are kept.
    private static func isHidden(_ scalar: Unicode.Scalar) -> Bool {
        // Test the numeric value of the character against the lists below.
        switch scalar.value {
        // Tab, line feed and carriage return are ordinary layout and stay as they are.
        case 0x09, 0x0A, 0x0D: return false
        // Control ranges and the direction/separator marks are hidden.
        case 0x00...0x1F, 0x7F...0x9F, 0x2028, 0x2029, 0x202A...0x202E, 0x2066...0x2069, 0xFEFF: return true
        // Everything else, including emoji joiners, is shown as is.
        default: return false
        }
    }

    /// Turn the bytes a program printed into safe text. Input: ALL the bytes (read the pipe to the end first, so a character is
    /// never split in two). Output: a String where invalid UTF-8 bytes become U+FFFD (the replacement character) and each hidden
    /// character is written as <U+XXXX> (four or more hex digits). Side effects: none.
    /// The text of `data` read as UTF-8 in one piece (so no character is cut between reads). Bytes that are not valid
    /// UTF-8 show as the replacement character, and control or direction-changing characters show as <U+XXXX>.
    static func text(_ data: Data) -> String {
        // Build the result as a sequence of Unicode scalars (single code points).
        var out = String.UnicodeScalarView()
        // String(decoding:as:) never fails: it substitutes U+FFFD for bad bytes. Then go through each scalar.
        for scalar in String(decoding: data, as: UTF8.self).unicodeScalars {
            // Hidden character?
            if isHidden(scalar) {
                // Append the marker text, e.g. <U+202E>, formatted as at least 4 uppercase hex digits.
                out.append(contentsOf: String(format: "<U+%04X>", scalar.value).unicodeScalars)
            // Otherwise keep the character.
            } else {
                // Append it unchanged.
                out.append(scalar)
            }
        }
        // Convert the scalar sequence back to a String.
        return String(out)
    }
}
