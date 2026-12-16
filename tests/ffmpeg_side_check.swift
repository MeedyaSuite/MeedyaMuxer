// Runs FFmpegSide.decide (src/apple/FFmpegSide.swift) on the cases it reads from standard input, one per line, and prints the side.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Built with src/apple/FFmpegSide.swift by test_ffmpeg_automatic_choice.py. A line is: installed|bundled|choice|needs, where
// installed and bundled are comma-separated abilities or "-" for a missing pair, and needs is comma-separated or "-".
import Foundation  // readLine and Set come from here

/// The check program: prints "installed" or "bundled" for each input line.
@main
struct FFmpegSideCheck {
    /// Turns "a,b" into a set, and "-" into nil.
    static func abilities(_ text: Substring) -> Set<String>? {
        // "-" means the pair is missing.
        text == "-" ? nil : Set(text.split(separator: ",").map(String.init))
    }

    static func main() {
        // One answer per input line.
        while let line = readLine() {
            let parts = line.split(separator: "|", omittingEmptySubsequences: false)
            guard parts.count == 4 else { print("BAD"); continue }
            print(FFmpegSide.decide(installed: abilities(parts[0]), bundled: abilities(parts[1]), choice: String(parts[2]),
                                    needs: abilities(parts[3]) ?? []))
        }
    }
}
