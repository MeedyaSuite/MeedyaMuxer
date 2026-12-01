// Say how the trim player expects sections to start, so that a test can compare it with the worker.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/TrimPlayer.swift by test_trim_player.py.
// "table ROWS": ROWS is a JSON file of cases on forty pictures at 25 a second with a keyframe every tenth.
// "clips CASES": CASES is a JSON file of [path, start in seconds, output extension].
// One line is printed for each: the method, a tab and the message.

import AppKit

struct Row: Decodable {
    let codec: String
    let pixels: String
    let output: String
    let frame: Int
    var bFrames: Bool?
    var fieldOrder: String?
    var dolby: Bool?
    var sound: String?
    var later: Bool?
    var end: Int?
    var prefer: String?
    var width: Int?
    var height: Int?
}

@main
struct StartMethodCheck {
    static func line(_ method: StartMethod) -> String {
        switch method {
        case .copy: return "copy\t"
        case .leadIn(let hidden, let message): return "lead-in \(hidden)\t\(message)"
        case .recompress(let count, let message): return "recompress \(count)\t\(message)"
        case .keyframe(let message): return "keyframe\t\(message)"
        }
    }

    static func main() throws {
        let arguments = CommandLine.arguments
        let data = try Data(contentsOf: URL(fileURLWithPath: arguments[2]))
        if arguments[1] == "table" {
            for row in try JSONDecoder().decode([Row].self, from: data) {
                var timeline = ClipTimeline(stored: (0..<40).map { (Double($0) / 25 + 1, 0.04, $0 % 10 == 0) },
                                            fileStart: 1)
                timeline.video = VideoFacts(codec: row.codec, pixelFormat: row.pixels, fieldOrder: row.fieldOrder,
                                            width: row.width ?? 0, height: row.height ?? 0,
                                            hasBFrames: row.bFrames ?? false, dolbyVision: row.dolby ?? false,
                                            unlinedSound: row.sound.flatMap { VideoFacts.unlined($0) },
                                            pcmSound: row.sound?.hasPrefix("pcm_") ?? false,
                                            unappendedSound: row.sound.flatMap { VideoFacts.unappended($0) })
                print(line(timeline.startMethod(start: Double(row.frame - 1) / 25,
                                                end: row.end.map { Double($0) / 25 },
                                                destinationExtension: row.output, later: row.later ?? false,
                                                prefer: row.prefer ?? "automatic")))
            }
        } else {
            for entry in try JSONDecoder().decode([[String]].self, from: data) {
                let timeline = try ClipTimeline.read(URL(fileURLWithPath: entry[0]), in: HelperGroup())
                print(line(timeline.startMethod(start: Double(entry[1]), destinationExtension: entry[2])))
            }
        }
    }
}
