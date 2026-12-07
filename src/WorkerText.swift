// Reading text that another program printed: UTF-8 in, and nothing silently lost or mangled (#351).
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// A program started from a Finder-opened app has no language setting. MediaInfo then prints every character outside
/// ASCII in the old single-byte code, so a bullet becomes "?" and a middle dot or an accented letter becomes one
/// byte that is not valid UTF-8, which the window showed as a replacement box. Asking for a UTF-8 locale fixes the
/// cause; the reader below handles whatever still arrives.
enum WorkerText {
    /// The environment to start a text-printing tool with: the current one, with a UTF-8 language setting.
    static func environment(_ base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        var found = base
        found["LC_ALL"] = "en_US.UTF-8"
        found["LANG"] = "en_US.UTF-8"
        return found
    }

    /// Characters that are invisible or change how the text around them is drawn, shown as <U+XXXX> so that they can
    /// be seen. Tab, line feed and carriage return are text layout, and joiners inside emoji are kept.
    private static func isHidden(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value {
        case 0x09, 0x0A, 0x0D: return false
        case 0x00...0x1F, 0x7F...0x9F, 0x2028, 0x2029, 0x202A...0x202E, 0x2066...0x2069, 0xFEFF: return true
        default: return false
        }
    }

    /// The text of `data` read as UTF-8 in one piece (so no character is cut between reads). Bytes that are not valid
    /// UTF-8 show as the replacement character, and control or direction-changing characters show as <U+XXXX>.
    static func text(_ data: Data) -> String {
        var out = String.UnicodeScalarView()
        for scalar in String(decoding: data, as: UTF8.self).unicodeScalars {
            if isHidden(scalar) {
                out.append(contentsOf: String(format: "<U+%04X>", scalar.value).unicodeScalars)
            } else {
                out.append(scalar)
            }
        }
        return String(out)
    }
}
