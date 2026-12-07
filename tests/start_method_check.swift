// Say how the trim player expects sections to start, so that a test can compare it with the worker.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/TrimPlayer.swift by test_trim_player.py.
// "table ROWS": ROWS is a JSON file of cases on forty pictures at 25 a second with a keyframe every tenth.
// "clips CASES": CASES is a JSON file of [path, start in seconds, output extension].
// One line is printed for each: the method, a tab and the message.

// Why Swift: StartMethod and ClipTimeline.startMethod (src/TrimPlayer.swift) decide how a trimmed clip starts: copied
// as-is, with hidden lead-in pictures, recompressed from the start, or at the nearest keyframe. The Python worker has its
// own copy of this decision. This program prints the Swift answer for a table of cases so test_trim_player.py can
// compare it line by line with the worker, which keeps the two from drifting apart.
import AppKit

// One case from the JSON table. Optional fields default in the code below (for example no B-frames, no later cut).
struct Row: Decodable {
    // Video codec name as FFprobe reports it (for example h264).
    let codec: String
    // Pixel format (for example yuv420p10le).
    let pixels: String
    // Output container extension (mkv, mp4, mov).
    let output: String
    // 1-based number of the picture the section starts at.
    let frame: Int
    var bFrames: Bool?
    var fieldOrder: String?
    // Dolby Vision stream flag. Read from the table but not used below.
    var dolby: Bool?
    // Audio codec name; decides the unlined/unappended sound facts.
    var sound: String?
    var later: Bool?
    var end: Int?
    var prefer: String?
    var width: Int?
    var height: Int?
}

@main
struct StartMethodCheck {
    // Turns a StartMethod into one comparable text line: the method name, a tab, then its message (empty for copy).
    static func line(_ method: StartMethod) -> String {
        switch method {
        case .copy: return "copy\t"
        case .leadIn(let hidden, let message): return "lead-in \(hidden)\t\(message)"
        case .recompress(let count, let message): return "recompress \(count)\t\(message)"
        case .keyframe(let message): return "keyframe\t\(message)"
        }
    }

    // Argument 1 is the mode ("table" or "clips"), argument 2 the JSON file of cases.
    static func main() throws {
        let arguments = CommandLine.arguments
        let data = try Data(contentsOf: URL(fileURLWithPath: arguments[2]))
        if arguments[1] == "table" {
            for row in try JSONDecoder().decode([Row].self, from: data) {
                // A made-up clip of 40 pictures at 25 a second, starting 1 second into the file, with a keyframe every tenth picture.
                var timeline = ClipTimeline(stored: (0..<40).map { (Double($0) / 25 + 1, 0.04, $0 % 10 == 0) },
                                            fileStart: 1)
                // The video facts the decision depends on, taken from the case row.
                timeline.video = VideoFacts(codec: row.codec, pixelFormat: row.pixels, fieldOrder: row.fieldOrder,
                                            width: row.width ?? 0, height: row.height ?? 0,
                                            hasBFrames: row.bFrames ?? false,
                                            unlinedSound: row.sound.flatMap { VideoFacts.unlined($0) },
                                            pcmSound: row.sound?.hasPrefix("pcm_") ?? false,
                                            unappendedSound: row.sound.flatMap { VideoFacts.unappended($0) })
                // The start time is the chosen picture's time (frame number minus one, over 25).
                print(line(timeline.startMethod(start: Double(row.frame - 1) / 25,
                                                end: row.end.map { Double($0) / 25 },
                                                destinationExtension: row.output, later: row.later ?? false,
                                                prefer: row.prefer ?? "automatic")))
            }
        } else {
            // Mode "clips": each entry is [path, start seconds, output extension] of a real clip.
            for entry in try JSONDecoder().decode([[String]].self, from: data) {
                // Reads the clip's real picture table (runs the helper tools).
                let timeline = try ClipTimeline.read(URL(fileURLWithPath: entry[0]), in: HelperGroup())
                print(line(timeline.startMethod(start: Double(entry[1]), destinationExtension: entry[2])))
            }
        }
    }
}
