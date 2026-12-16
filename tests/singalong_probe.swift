// Read a file the way an Apple player does and print what a viewer gets from the sing-along subtitle track (D-447, #598).
// Copyright © 2026 MWBM Partners. All rights reserved.
// usage: singalong_probe FILE SECONDS [FROM]   (FROM = where to start playing, in seconds; default 0)
// Prints, one per line (tab separated):
//   OPTION <display name> <sample type> <language>      for every subtitle option the file offers
//   ON <time> <text with | for line breaks> <runs>      for every cue delivered while the first option is switched on
//   OFF <number of cues delivered>                       the same run with the option switched off (must be 0)
// where runs is "piece of text=#RRGGBB" for each coloured run, separated by the double bar character. The colours come from the player's own text attributes, so this proves
// what AVFoundation delivers, not what QuickTime Player or Apple TV show (they were not run).
import AVFoundation
import AppKit

/// Four letters of a media sub-type code.
func fourcc(_ v: FourCharCode) -> String {
    let bytes = [UInt8((v >> 24) & 0xff), UInt8((v >> 16) & 0xff), UInt8((v >> 8) & 0xff), UInt8(v & 0xff)]
    return String(bytes: bytes, encoding: .ascii) ?? "\(v)"
}

/// Collects the cues a player pushes out, with each coloured run.
final class Collector: NSObject, AVPlayerItemLegibleOutputPushDelegate {
    var lines: [String] = []
    var count = 0
    /// Called by the player for every cue it would show: keeps the text and the colour of each run.
    func legibleOutput(_ output: AVPlayerItemLegibleOutput, didOutputAttributedStrings strings: [NSAttributedString],
                       nativeSampleBuffers: [Any], forItemTime itemTime: CMTime) {
        for text in strings {
            count += 1
            var runs: [String] = []
            text.enumerateAttributes(in: NSRange(location: 0, length: text.length)) { attributes, range, _ in
                let piece = (text.string as NSString).substring(with: range)
                for (key, value) in attributes where key.rawValue.contains("ForegroundColorARGB") {
                    if let argb = value as? [NSNumber], argb.count >= 4 {
                        let rgb = argb[1...3].map { Int(($0.doubleValue * 255).rounded()) }
                        runs.append(String(format: "%@=#%02X%02X%02X", piece, rgb[0], rgb[1], rgb[2]))
                    }
                }
            }
            // With ALLATTR=1 every attribute of every run is printed too (for finding out what a player delivers, such as positions).
            if ProcessInfo.processInfo.environment["ALLATTR"] != nil {
                text.enumerateAttributes(in: NSRange(location: 0, length: text.length)) { attributes, range, _ in
                    let all = attributes.map { "\($0.key.rawValue.replacingOccurrences(of: "CMTextMarkupAttribute_", with: ""))=\($0.value)" }.sorted()
                    lines.append("ATTR\t\((text.string as NSString).substring(with: range))\t" + all.joined(separator: "; ").replacingOccurrences(of: "\n", with: " "))
                }
            }
            lines.append(String(format: "ON\t%.3f\t%@\t%@", itemTime.seconds, text.string.replacingOccurrences(of: "\n", with: "|"), runs.joined(separator: "\u{2016}")))
        }
    }
}

let arguments = CommandLine.arguments
guard arguments.count >= 3 else { print("usage: singalong_probe FILE SECONDS"); exit(2) }
let asset = AVURLAsset(url: URL(fileURLWithPath: arguments[1]))
let seconds = Double(arguments[2]) ?? 8
let from = arguments.count > 3 ? Double(arguments[3]) ?? 0 : 0
let done = DispatchSemaphore(value: 0)
Task { @MainActor in
    guard let group = try? await asset.loadMediaSelectionGroup(for: .legible) else { print("NO legible group"); exit(1) }
    for option in group.options {
        print("OPTION\t\(option.displayName)\t\(option.mediaSubTypes.map { fourcc($0.uint32Value) })\t\(option.extendedLanguageTag ?? "-")")
    }
    guard let option = group.options.first else { exit(1) }
    for on in [true, false] {
        let item = AVPlayerItem(asset: asset)
        let output = AVPlayerItemLegibleOutput()
        let collector = Collector()
        output.setDelegate(collector, queue: .main)
        item.add(output)
        item.select(on ? option : nil, in: group)
        let player = AVPlayer(playerItem: item)
        player.isMuted = true
        player.appliesMediaSelectionCriteriaAutomatically = false
        if from > 0 { await player.seek(to: CMTime(seconds: from, preferredTimescale: 90000), toleranceBefore: .zero, toleranceAfter: .zero) }
        player.play()
        let end = Date().addingTimeInterval(seconds)
        while Date() < end { try? await Task.sleep(nanoseconds: 50_000_000) }
        player.pause()
        if on { collector.lines.forEach { print($0) } } else { print("OFF\t\(collector.count)") }
    }
    exit(0)
}
RunLoop.main.run()
