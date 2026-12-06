// Play a join clip, step through it frame by frame and choose where it starts and ends.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pictures and sound are decoded by FFmpeg, so every file the app can join can be previewed, and
// frames are counted exactly as the join counts them.

import AppKit
import AVFoundation
import SwiftUI

/// One entry in the join list. The same file may appear in several entries, each with its own section.
struct JoinClip: Identifiable, Hashable {
    let id = UUID()
    let url: URL
}

/// Finds FFmpeg in the same places the worker looks.
enum MediaTools {
    static func find(_ name: String) -> URL? {
        ["/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin", "/opt/homebrew/bin",
         "/usr/local/bin", "/usr/bin", "/opt/homebrew/opt/ffmpeg/bin", "/usr/local/opt/ffmpeg/bin"]
            .map { URL(fileURLWithPath: $0).appendingPathComponent(name) }
            .first { FileManager.default.isExecutableFile(atPath: $0.path) }
    }
}

/// The FFmpeg tools one part of the trim player has started, so that none outlives what asked for it.
///
/// They write only to a pipe, so ending one at once loses nothing. A polite request to stop is not enough:
/// FFmpeg that is waiting for its pipe to be read does not act on it. Ending the tool also ends the read
/// waiting on it, so a pipe is never closed under the thread that reads it.
final class HelperGroup: @unchecked Sendable {
    private static let lock = NSLock()
    /// Every tool still running, for quitting.
    private static var running: [Process] = []
    private static var quitting = false
    private var processes: [Process] = []
    private var ended = false

    /// Start a tool, unless this group has been ended or the app is quitting.
    func start(_ process: Process) throws {
        Self.lock.lock(); defer { Self.lock.unlock() }
        guard !ended, !Self.quitting else { throw TrimError("The preview was stopped.") }
        try process.run()
        processes.append(process)
        Self.running.removeAll { !$0.isRunning }
        Self.running.append(process)
    }

    /// End this group's tools and start no more.
    func end() {
        Self.lock.lock(); defer { Self.lock.unlock() }
        ended = true
        processes.forEach(Self.endNow)
        processes = []
    }

    /// End every group's tools, for quitting the app.
    static func quit() {
        lock.lock(); defer { lock.unlock() }
        quitting = true
        running.forEach(endNow)
        running = []
    }

    private static func endNow(_ process: Process) {
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }

    deinit { end() }
}

/// How the user asked sections to start: in Settings, for MP4 and MOV and for MKV, and for one section in the
/// player. A stored value that is missing means "automatic" (src/exact_starts.py, docs/plans/exact-starts.md 4.11).
enum StartChoice {
    static let mp4Key = "exactStartsMP4"
    static let mkvKey = "exactStartsMKV"
    static let all = ["automatic", "lead-in", "recompress", "keyframe"]

    /// The name a person reads for a choice.
    static func title(_ choice: String) -> String {
        switch choice {
        case "lead-in": return "Hidden lead-in"
        case "recompress": return "Re-compression"
        case "keyframe": return "Keyframe start"
        default: return "Automatic"
        }
    }

    /// The setting for a kind of output file.
    static func setting(forExtension kind: String) -> String {
        let key = ["mp4", "mov"].contains(kind.lowercased()) ? mp4Key : mkvKey
        let stored = UserDefaults.standard.string(forKey: key) ?? "automatic"
        return all.contains(stored) ? stored : "automatic"
    }
}

/// What an MKV declares when a recording changes picture shape (D-049, docs/plans/run-plan.md P33). MP4 and MOV
/// keep every shape, so this applies to MKV and WebM only. A stored value that is missing or unknown means
/// "longest", so settings written before this one existed behave as the default.
enum PictureShapeChoice {
    static let key = "pictureShapeChoice"
    static let all = ["longest", "first", "ask"]

    /// The name a person reads for a choice.
    static func title(_ choice: String) -> String {
        switch choice {
        case "first": return "First part"
        case "ask": return "Ask for each file"
        default: return "Longest-running part"
        }
    }

    /// The setting in force, from what is stored.
    static func setting(stored: String? = UserDefaults.standard.string(forKey: key)) -> String {
        stored.flatMap { all.contains($0) ? $0 : nil } ?? "longest"
    }

    /// What the worker is told for a file: "longest", "first" or "choose:N" for the Nth shape in its list.
    /// "ask" with no answer to follow means the default.
    static func forWorker(_ choice: String, shapes: Int) -> String {
        if choice.hasPrefix("choose:") {
            let number = Int(choice.dropFirst(7)) ?? 0
            return (1...max(shapes, 1)).contains(number) ? choice : "longest"
        }
        return choice == "first" ? "first" : "longest"
    }
}

/// What the choice of how a section starts depends on, as far as the player can read it.
struct VideoFacts {
    var codec = ""
    var pixelFormat = ""
    var fieldOrder: String?
    /// The size of the pictures, in pixels, which says how much room re-compressing some would need.
    var width = 0
    var height = 0
    /// FFmpeg says the video has B-frames.
    var hasBFrames = false
    /// The first sound a join cannot line up around hidden pictures, by the name the app gives it.
    var unlinedSound: String?
    /// The clip has PCM sound, which a join can place around hidden pictures in its first section only.
    var pcmSound = false
    /// The first sound MKVToolNix does not append, which an exact start in MKV needs.
    var unappendedSound: String?

    /// Sound that stops an exact start in MKV (src/remux_helper.py, append_obstacle), by the name the app gives it.
    static func unappended(_ codec: String) -> String? {
        if codec.hasPrefix("pcm_") { return "PCM" }
        return ["flac", "vorbis"].contains(codec) ? codec.uppercased() : nil
    }

    /// Sound whose packets an MP4 or MOV join can place (src/remux_helper.py, can_line_up).
    static func unlined(_ codec: String) -> String? {
        if ["aac", "mp3", "mp2", "ac3", "eac3", "dts"].contains(codec) || codec.hasPrefix("pcm_") { return nil }
        return ["truehd": "TrueHD", "opus": "Opus"][codec] ?? codec.uppercased().replacingOccurrences(of: "_", with: " ")
    }
}

extension VideoFacts {
    /// Read from FFprobe's description of a clip's streams.
    init(streams json: String) {
        self.init()
        struct Described: Decodable {
            struct Stream: Decodable {
                struct Side: Decodable { let side_data_type: String? }
                let codec_type: String?
                let codec_name: String?
                let pix_fmt: String?
                let field_order: String?
                let width: Int?
                let height: Int?
                let has_b_frames: Int?
                let disposition: [String: Int]?
                let side_data_list: [Side]?
            }
            let streams: [Stream]
        }
        guard let found = try? JSONDecoder().decode(Described.self, from: Data(json.utf8)) else { return }
        if let video = found.streams.first(where: {
            $0.codec_type == "video" && $0.disposition?["attached_pic"] != 1
        }) {
            codec = video.codec_name ?? ""
            pixelFormat = video.pix_fmt ?? ""
            fieldOrder = video.field_order
            width = video.width ?? 0
            height = video.height ?? 0
            hasBFrames = (video.has_b_frames ?? 0) > 0
        }
        pcmSound = found.streams.contains { $0.codec_type == "audio" && ($0.codec_name ?? "").hasPrefix("pcm_") }
        unlinedSound = found.streams.filter { $0.codec_type == "audio" }
            .compactMap { VideoFacts.unlined($0.codec_name ?? "") }.first
        unappendedSound = found.streams.filter { $0.codec_type == "audio" }
            .compactMap { VideoFacts.unappended($0.codec_name ?? "") }.first
    }
}

/// How a section from a chosen start will begin. Frame numbers in the messages count from 1.
enum StartMethod: Equatable {
    /// On the chosen picture, which is a keyframe.
    case copy
    /// On the chosen picture, with this many pictures before it kept and hidden.
    case leadIn(Int, String)
    /// On the chosen picture, by encoding this many pictures from it again without loss.
    case recompress(Int, String)
    /// Earlier, at the keyframe before, and why.
    case keyframe(String)

    /// What the join does to start on the chosen picture, or nil where it needs to do nothing or cannot.
    var exactMessage: String? {
        switch self {
        case .leadIn(_, let message), .recompress(_, let message): return message
        case .copy, .keyframe: return nil
        }
    }
}

/// Every picture of a clip's video, in the order shown, and the cuts a join would really make.
struct ClipTimeline {
    struct Picture {
        let time: Double
        let duration: Double
        let key: Bool
        /// The file marks this picture as not to be shown, such as a lead-in left by an earlier cut.
        var hidden = false
        /// Position in the stored (decoding) order.
        let stored: Int
    }

    /// Pictures in the order shown. Frame 1 is the first.
    let pictures: [Picture]
    /// The same pictures in stored order.
    private let storedOrder: [Picture]
    /// What FFmpeg counts seek positions from.
    let fileStart: Double
    var video = VideoFacts()

    var origin: Double { pictures.first?.time ?? 0 }
    var count: Int { pictures.count }
    var length: Double { (pictures.map { $0.time + $0.duration }.max() ?? 0) - origin }

    /// stored: (time, duration, key) in stored order.
    init(stored: [(Double, Double, Bool)], fileStart: Double, hidden: Set<Int> = []) {
        let numbered = stored.enumerated().map {
            Picture(time: $1.0, duration: $1.1, key: $1.2, hidden: hidden.contains($0), stored: $0)
        }
        storedOrder = numbered
        pictures = numbered.sorted { $0.time < $1.time }
        self.fileStart = fileStart
    }

    /// The first picture at or after a frame that can be shown.
    func visible(from frame: Int) -> Int? { (frame..<count).first { !pictures[$0].hidden } }

    /// Seconds from the first picture to the start of a frame.
    func time(of frame: Int) -> Double { pictures[frame].time - origin }

    func frame(atOrBefore seconds: Double) -> Int {
        var low = 0, high = count - 1
        while low < high {
            let middle = (low + high + 1) / 2
            if pictures[middle].time - origin <= seconds + 0.0005 { low = middle } else { high = middle - 1 }
        }
        return low
    }

    func keyframe(from frame: Int, forward: Bool) -> Int {
        let range: [Int] = forward ? Array(stride(from: frame + 1, to: count, by: 1))
            : Array(stride(from: frame - 1, through: 0, by: -1))
        return range.first { pictures[$0].key } ?? frame
    }

    /// Where the kept section really begins: the last keyframe at or before the chosen start.
    func cutStart(_ start: Double?) -> Double {
        guard let start, start > 0 else { return 0 }
        let keys = storedOrder.filter { $0.key && $0.time <= origin + start + 0.001 }
        return (keys.last?.time ?? origin) - origin
    }

    /// Where the kept section really ends: after the first stored picture by which the chosen end is covered
    /// and everything left out is shown later. Without reordered pictures that is exactly the chosen end.
    func cutEnd(_ end: Double?, start: Double?) -> Double {
        guard let end else { return length }
        let begin = cutStart(start)
        guard let first = storedOrder.firstIndex(where: { $0.key && abs($0.time - origin - begin) < 0.0005 })
            ?? storedOrder.firstIndex(where: { $0.key }) else { return length }
        var later = [Double](repeating: .infinity, count: storedOrder.count + 1)
        for position in storedOrder.indices.reversed() {
            later[position] = min(storedOrder[position].time, later[position + 1])
        }
        var covered = -Double.infinity
        for position in first..<max(storedOrder.count - 1, first) {
            covered = max(covered, storedOrder[position].time + storedOrder[position].duration)
            if covered >= origin + end - 0.001 && later[position + 1] >= covered - 0.002 { return covered - origin }
        }
        return length
    }

    /// Whether a picture is stored before one that is shown earlier, or FFmpeg says the video has B-frames.
    var reordersPictures: Bool {
        video.hasBFrames || zip(storedOrder, storedOrder.dropFirst()).contains { $1.time < $0.time }
    }

    /// How a section starting at a time will begin: a copy of the rules in src/exact_starts.py, for showing before
    /// the join. The join reads more of the file than this and has the last word.
    /// later says the section is not the first of the join.
    /// prefer is what the user asked for in Settings or for this section: "automatic", "lead-in", "recompress" or
    /// "keyframe". A method that cannot be used gives way to the next in the chain.
    func startMethod(start: Double?, end: Double? = nil, destinationExtension: String,
                     later: Bool = false, prefer: String = "automatic") -> StartMethod {
        guard let start, start > 0, !pictures.isEmpty else { return .copy }
        let at = origin + start + 0.001
        let wanted = pictures.lastIndex { $0.time <= at } ?? 0
        if pictures[wanted].key { return .copy }
        let first = pictures.lastIndex { $0.key && $0.time <= at } ?? pictures.firstIndex { $0.key } ?? 0
        let early = wanted - first
        if early <= 0 { return .copy }
        let frame = wanted + 1
        let starts = "it starts \(early) frame(s) early, at keyframe \(first + 1)."
        let quickTime = ["mp4", "mov"].contains(destinationExtension.lowercased())
        let known = ["h264", "hevc"].contains(video.codec)
        let heldBack = known && reordersPictures
        let latePCM = later && video.pcmSound
        let advice = known && !heldBack && video.unlinedSound == nil && !latePCM
            ? " Choose MP4 or MOV for an exact start." : ""
        let notKeyframe = "Frame \(frame) is not a keyframe."
        let otherCodec = "\(notKeyframe) Exact starts are available for H.264 and HEVC video, so this section starts "
            + "\(early) frame(s) early, at keyframe \(first + 1)."
        if prefer == "keyframe" {
            return .keyframe("\(notKeyframe) You asked for sections to start at a keyframe, so \(starts)")
        }
        if quickTime {
            guard known else { return .keyframe(otherCodec) }
            // Why a hidden lead-in cannot be used, as the message of the keyframe start it would give.
            var leadStop: String?
            if heldBack {
                let kind = video.codec == "h264" ? "H.264" : "HEVC"
                leadStop = "\(notKeyframe) Exact starts for \(kind) video with B-frames in MP4 or MOV are not yet "
                    + "confirmed to play smoothly in Apple's players, so this section starts "
                    + "\(early) frame(s) early, at keyframe \(first + 1)."
            } else if let sound = video.unlinedSound {
                leadStop = "\(notKeyframe) An exact start is not available because its \(sound) sound cannot "
                    + "be lined up around hidden pictures, so \(starts)"
            } else if latePCM {
                leadStop = "\(notKeyframe) An exact start is not available because its PCM sound cannot be "
                    + "lined up around hidden pictures in a section after the first, so \(starts)"
            }
            let lead: StartMethod? = leadStop == nil ? .leadIn(early, "\(notKeyframe) The join keeps the "
                + "\(early) frame(s) before it hidden, so this section starts exactly at frame \(frame). Nothing is "
                + "re-encoded. That was exact in tests with Apple's video reader and with FFmpeg, which players such "
                + "as IINA are built on. VLC may show a frame or two of the hidden part where the section starts.") : nil
            var recompress: StartMethod?
            if video.codec == "hevc", let count = nextKeyframe(after: wanted).map({ $0 - wanted }) {
                let reaches = end.map { pictures[wanted + count].time - origin < $0 - 0.001 } ?? true
                let deep = video.pixelFormat.replacingOccurrences(of: "yuv420p", with: "").contains("10") ? 2 : 1
                let bytes = count * video.width * video.height * 3 / 2 * deep * 3 / 2
                let possible = usable(video: video, ends: reaches) && video.unappendedSound == nil
                    && video.unlinedSound == nil && !latePCM
                    && (prefer == "recompress" || (count <= 250 && bytes <= 2_000_000_000))
                if possible {
                    let alternative = lead == nil
                        ? "keyframe \(first + 1) instead and says so."
                        : "a hidden lead-in of \(early) frame(s) instead."
                    recompress = .recompress(count, "\(notKeyframe) The join re-compresses frames \(frame) to "
                        + "\(frame + count - 1) (\(count) frame(s)) without any loss of quality and copies the rest, so "
                        + "this section starts exactly at frame \(frame). It plays exactly in Apple's players, "
                        + "FFmpeg-based players such as IINA, and VLC. Where that cannot be done or checked, for "
                        + "example for frames that carry HDR10+ or caption data, the join uses \(alternative)")
                }
            }
            if let chosen = prefer == "lead-in" ? (lead ?? recompress) : (recompress ?? lead) { return chosen }
            return .keyframe(leadStop ?? "\(notKeyframe) \(starts)")
        }
        if video.codec == "hevc" {
            let reason: String?
            if !["yuv420p", "yuv420p10le"].contains(video.pixelFormat) {
                if video.pixelFormat.contains("422") || video.pixelFormat.contains("444") {
                    reason = "uses 4:2:2 or 4:4:4 colour"
                } else if video.pixelFormat.replacingOccurrences(of: "yuv420p", with: "").contains("12") {
                    reason = "is 12-bit"
                } else {
                    reason = "uses the picture format \(video.pixelFormat.isEmpty ? "that cannot be identified" : video.pixelFormat)"
                }
            } else if let order = video.fieldOrder, !["progressive", "unknown"].contains(order) {
                reason = "is interlaced"
            } else if let next = nextKeyframe(after: wanted),
                      end.map({ pictures[next].time - origin < $0 - 0.001 }) ?? true {
                reason = nil
            } else {
                reason = "ends before its next keyframe"
            }
            if let reason {
                return .keyframe("Frame \(frame) is not a keyframe, and this video \(reason), so it cannot be started "
                                 + "exactly in MKV yet: \(starts)\(advice)")
            }
            if let sound = video.unappendedSound {
                return .keyframe("\(notKeyframe) An exact start in MKV is not available because MKVToolNix cannot "
                                 + "append the \(sound) sound in this join, so \(starts)")
            }
            let count = (nextKeyframe(after: wanted) ?? wanted) - wanted
            return .recompress(count, "\(notKeyframe) The join re-compresses frames \(frame) to \(frame + count - 1) "
                               + "(\(count) frame(s)) without any loss of quality and copies the rest, so this "
                               + "section starts exactly at frame \(frame). Where that cannot be done or checked, for "
                               + "example for frames that carry HDR10+ or caption data, it starts at keyframe "
                               + "\(first + 1) instead, and the join says so.")
        }
        if video.codec == "h264" {
            return .keyframe("\(notKeyframe) An exact H.264 start in MKV would need a kind of H.264 that common "
                             + "players decode wrongly, so \(starts)\(advice)")
        }
        return .keyframe(otherCodec)
    }

    /// Whether HEVC of this kind and a run to its next keyframe can be re-compressed at all (src/exact_starts.py,
    /// _reason_against_recompression).
    func usable(video: VideoFacts, ends: Bool) -> Bool {
        ["yuv420p", "yuv420p10le"].contains(video.pixelFormat)
            && ["progressive", "unknown"].contains(video.fieldOrder ?? "progressive") && ends
    }

    /// The first keyframe after a frame, if there is one.
    func nextKeyframe(after frame: Int) -> Int? {
        (frame + 1..<max(count, frame + 1)).first { pictures[$0].key }
    }

    static func label(_ seconds: Double) -> String {
        let milliseconds = Int((max(seconds, 0) * 1000).rounded())
        return String(format: "%d:%02d:%02d.%03d", milliseconds / 3_600_000, milliseconds / 60_000 % 60,
                      milliseconds / 1000 % 60, milliseconds % 1000)
    }

    /// Read the clip's packet table. Nothing is decoded. Ending the group abandons the reading.
    static func read(_ source: URL, in helpers: HelperGroup) throws -> ClipTimeline {
        guard let ffprobe = MediaTools.find("ffprobe") else { throw TrimError("FFmpeg is not installed. Use Set Up Tools.") }
        let start = try output(ffprobe, ["-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0", source.path],
                               in: helpers)
        let table = try output(ffprobe, ["-v", "error", "-select_streams", "V:0", "-show_entries",
                                         "packet=pts_time,dts_time,duration_time,flags", "-of", "compact=p=0", source.path],
                               in: helpers)
        var stored: [(Double, Double, Bool)] = []
        var hidden: Set<Int> = []
        for line in table.split(separator: "\n") {
            var fields: [Substring: Substring] = [:]
            for piece in line.split(separator: "|") {
                let pair = piece.split(separator: "=", maxSplits: 1)
                if pair.count == 2 { fields[pair[0]] = pair[1] }
            }
            guard let time = fields["pts_time"].flatMap({ Double($0) }) ?? fields["dts_time"].flatMap({ Double($0) }) else { continue }
            if fields["flags"]?.contains("D") ?? false { hidden.insert(stored.count) }
            stored.append((time, fields["duration_time"].flatMap { Double($0) } ?? 0, fields["flags"]?.contains("K") ?? false))
        }
        guard !stored.isEmpty else { throw TrimError("This clip has no video pictures to show.") }
        let streams = try output(ffprobe, ["-v", "error", "-show_entries",
                                           "stream=codec_type,codec_name,pix_fmt,field_order,has_b_frames:"
                                           + "stream_disposition=attached_pic:stream_side_data=side_data_type",
                                           "-of", "json", source.path], in: helpers)
        // Some containers record no durations. The usual spacing stands in.
        let times = stored.map(\.0).sorted()
        let steps = zip(times.dropFirst(), times).map { $0 - $1 }.sorted()
        let usual = steps.isEmpty ? 0.04 : steps[steps.count / 2]
        var timeline = ClipTimeline(stored: stored.map { ($0.0, $0.1 > 0 ? $0.1 : usual, $0.2) },
                                    fileStart: Double(start.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0,
                                    hidden: hidden)
        timeline.video = VideoFacts(streams: streams)
        return timeline
    }

    private static func output(_ tool: URL, _ arguments: [String], in helpers: HelperGroup) throws -> String {
        let process = Process(), pipe = Pipe()
        process.executableURL = tool
        process.arguments = arguments
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        try helpers.start(process)
        try? pipe.fileHandleForWriting.close()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { throw TrimError("The clip could not be read.") }
        return String(decoding: data, as: UTF8.self)
    }
}

struct TrimError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

/// Runs FFmpeg to produce preview pictures as a stream of JPEG images.
enum PictureDecoder {
    static let countedFrames = 200
    /// The widths preview pictures are decoded at, in pixels. A picture is never made wider than the file's own.
    static let widths = [960, 1920, 2560]

    /// The width for a picture area this many pixels wide: the first step that fills it, else the widest.
    static func width(forPane pixels: Int) -> Int { widths.first { $0 >= pixels } ?? widths[widths.count - 1] }

    static func arguments(_ source: URL, timeline: ClipTimeline, from frame: Int, count: Int?,
                          width: Int = PictureDecoder.widths[0]) -> [String] {
        // Seek to just before the wanted picture. FFmpeg then decodes from the keyframe and starts there.
        let picture = timeline.pictures[frame]
        let seek = picture.time - timeline.fileStart - picture.duration / 2
        var arguments = ["-v", "error", "-nostdin"]
        // Near the start, seeking can land a picture early, and counting from the beginning costs little.
        let counted = frame < countedFrames
        if !counted { arguments += ["-ss", String(format: "%.6f", seek)] }
        arguments += ["-i", source.path, "-map", "0:V:0", "-fps_mode", "passthrough"]
        if let count { arguments += ["-frames:v", String(count)] }
        // Square pixels and a preview width keep decoding quick.
        // Counted among the pictures the decoder gives out: some files hide pictures the packet table lists.
        let skip = counted ? timeline.pictures[..<frame].filter { !$0.hidden }.count : 0
        let select = skip > 0 ? "select='gte(n,\(skip))'," : ""
        arguments += ["-vf", select + "scale='trunc(iw*max(sar,1))':ih,scale='min(\(width),iw)':-2", "-c:v", "mjpeg", "-q:v", "4",
                      "-f", "image2pipe", "pipe:1"]
        return arguments
    }

    /// Split complete JPEG images off the front of a buffer.
    static func images(from buffer: inout Data) -> [Data] {
        var found: [Data] = []
        let end = Data([0xFF, 0xD9])
        while let range = buffer.range(of: end) {
            found.append(buffer.subdata(in: buffer.startIndex..<range.upperBound))
            buffer.removeSubrange(buffer.startIndex..<range.upperBound)
        }
        return found
    }

    static func decode(_ source: URL, timeline: ClipTimeline, from frame: Int, count: Int, width: Int,
                       in helpers: HelperGroup) -> [Data] {
        guard let ffmpeg = MediaTools.find("ffmpeg") else { return [] }
        let process = Process(), pipe = Pipe()
        process.executableURL = ffmpeg
        process.arguments = arguments(source, timeline: timeline, from: frame, count: count, width: width)
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        guard (try? helpers.start(process)) != nil else { return [] }
        try? pipe.fileHandleForWriting.close()
        var data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return images(from: &data)
    }
}

/// The still pictures kept ready, limited by their size in memory: a wide picture is several times a narrow one, so a
/// number of pictures would not say how much they hold.
enum PictureCache {
    static let budget = 160 * 1024 * 1024
    /// Pictures this near the one shown are kept whatever the budget, or stepping would decode them again and again.
    static let always = 8

    /// The cache brought inside the budget, dropping the pictures furthest from the one shown first.
    static func trimmed(_ cache: [Int: Data], around shown: Int, budget: Int = PictureCache.budget) -> [Int: Data] {
        var total = cache.values.reduce(0) { $0 + $1.count }
        guard total > budget else { return cache }
        var kept = cache
        for number in cache.keys.sorted(by: { (abs($0 - shown), $0) > (abs($1 - shown), $1) }) {
            if total <= budget || abs(number - shown) <= always { break }
            total -= kept.removeValue(forKey: number)?.count ?? 0
        }
        return kept
    }
}

/// Plays a clip: pictures and the first audio track, both decoded by FFmpeg from the same position.
private final class Playback: @unchecked Sendable {
    private let helpers = HelperGroup()
    private let engine = AVAudioEngine()
    private let node = AVAudioPlayerNode()
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    private let lock = NSLock()
    /// Keeps sound from being started while, or after, the engine is stopped.
    private let soundLock = NSLock()
    private var pictures: [Data] = []
    private var ended = false
    private var stopped = false

    init() {
        engine.attach(node)
        engine.connect(node, to: engine.mainMixerNode, format: format)
    }

    private func launch(_ arguments: [String]) -> FileHandle? {
        guard let ffmpeg = MediaTools.find("ffmpeg") else { return nil }
        let process = Process(), pipe = Pipe()
        process.executableURL = ffmpeg
        process.arguments = arguments
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        guard (try? helpers.start(process)) != nil else { return nil }
        try? pipe.fileHandleForWriting.close()
        return pipe.fileHandleForReading
    }

    private var isStopped: Bool { lock.lock(); defer { lock.unlock() }; return stopped }

    func start(_ source: URL, timeline: ClipTimeline, from frame: Int, muted: Bool, width: Int) {
        if let video = launch(PictureDecoder.arguments(source, timeline: timeline, from: frame, count: nil, width: width)) {
            Thread.detachNewThread { [weak self] in
                var buffer = Data()
                while let self, !self.isStopped {
                    // Reading pauses while enough pictures wait, which pauses FFmpeg too.
                    self.lock.lock(); let waiting = self.pictures.count; self.lock.unlock()
                    if waiting > 48 { Thread.sleep(forTimeInterval: 0.02); continue }
                    let block = video.availableData
                    if block.isEmpty { break }
                    buffer.append(block)
                    let found = PictureDecoder.images(from: &buffer)
                    self.lock.lock(); self.pictures += found; self.lock.unlock()
                }
                self?.lock.lock(); self?.ended = true; self?.lock.unlock()
            }
        }
        let seek = timeline.pictures[frame].time - timeline.fileStart
        let sound = ["-v", "error", "-nostdin", "-ss", String(format: "%.6f", max(seek, 0)), "-i", source.path,
                     "-map", "0:a:0?", "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "pipe:1"]
        // The engine starts first, so no sound is decoded when it cannot be played.
        guard !muted, (try? engine.start()) != nil, let audio = launch(sound) else { return }
        // Eight buffers may wait. Counting up from none allows release while some are still held.
        let slots = DispatchSemaphore(value: 0)
        for _ in 0..<8 { slots.signal() }
        Thread.detachNewThread { [weak self] in
            var buffer = Data()
            let chunk = 4800 * 8
            while let self, !self.isStopped {
                let block = audio.availableData
                if block.isEmpty { break }
                buffer.append(block)
                while buffer.count >= chunk && !self.isStopped {
                    guard let sound = AVAudioPCMBuffer(pcmFormat: self.format, frameCapacity: 4800) else { return }
                    sound.frameLength = 4800
                    buffer.prefix(chunk).withUnsafeBytes { bytes in
                        let values = bytes.bindMemory(to: Float.self)
                        for n in 0..<4800 {
                            sound.floatChannelData![0][n] = values[2 * n]
                            sound.floatChannelData![1][n] = values[2 * n + 1]
                        }
                    }
                    buffer.removeFirst(chunk)
                    while slots.wait(timeout: .now() + 0.1) == .timedOut { if self.isStopped { return } }
                    self.soundLock.lock()
                    if !self.isStopped {
                        self.node.scheduleBuffer(sound) { slots.signal() }
                        if !self.node.isPlaying && self.engine.isRunning { self.node.play() }
                    }
                    self.soundLock.unlock()
                }
            }
        }
    }

    /// The next waiting picture, and whether the video has finished.
    func take(_ count: Int) -> (Data?, Int, Bool) {
        lock.lock(); defer { lock.unlock() }
        let number = min(count, pictures.count)
        guard number > 0 else { return (nil, 0, ended) }
        let last = pictures[number - 1]
        pictures.removeFirst(number)
        return (last, number, false)
    }

    var hasPictures: Bool { lock.lock(); defer { lock.unlock() }; return !pictures.isEmpty }

    func stop() {
        lock.lock(); stopped = true; pictures = []; lock.unlock()
        helpers.end()
        soundLock.lock(); defer { soundLock.unlock() }
        node.stop()
        engine.stop()
    }
}

/// The state of the trim player for one clip.
@MainActor
final class TrimModel: ObservableObject {
    @Published private(set) var timeline: ClipTimeline?
    @Published private(set) var picture: NSImage?
    @Published private(set) var frame = 0
    @Published private(set) var playing = false
    @Published private(set) var problem = ""
    @Published var muted = false

    private(set) var source: URL?
    /// The tools reading the loaded clip and decoding its still pictures.
    private var helpers = HelperGroup()
    private var cache: [Int: Data] = [:]
    /// The width pictures are decoded at now, one of `PictureDecoder.widths`, to suit the picture area.
    private(set) var decodeWidth = PictureDecoder.widths[0]
    private var widthWait: Task<Void, Never>?
    private var wanted = 0
    private var decoding = false
    private var playback: Playback?
    private var clock: Timer?
    private var playStart = 0
    private var playTime: Date?
    private var shown = 0
    private var generation = 0

    func load(_ clip: URL) {
        stop()
        helpers.end()
        helpers = HelperGroup()
        let reading = helpers
        generation += 1
        let current = generation
        source = clip
        timeline = nil
        picture = nil
        problem = ""
        frame = 0
        cache = [:]
        Task {
            do {
                let read = try await Task.detached(priority: .userInitiated) { try ClipTimeline.read(clip, in: reading) }.value
                guard current == generation else { return }
                timeline = read
                show(0)
            } catch {
                guard current == generation else { return }
                problem = error.localizedDescription
            }
        }
    }

    /// Move to a frame, stopping playback.
    func show(_ target: Int) {
        guard let timeline else { return }
        if playing { stop() }
        frame = min(max(target, 0), timeline.count - 1)
        wanted = frame
        if let data = cache[frame] { picture = NSImage(data: data) }
        // Keep pictures ready on both sides, so stepping either way is immediate.
        let missing = (max(frame - 6, 0)...min(frame + 6, timeline.count - 1)).contains { cache[$0] == nil }
        if missing { decodeAround() }
    }

    func step(_ amount: Int) { show(frame + amount) }

    func jump(seconds: Double) {
        guard let timeline else { return }
        show(timeline.frame(atOrBefore: timeline.time(of: frame) + seconds))
    }

    func keyframe(forward: Bool) {
        guard let timeline else { return }
        show(timeline.keyframe(from: frame, forward: forward))
    }

    /// The picture area is this many pixels wide. When that calls for another width, the pictures are decoded again
    /// once the size has stopped changing and no mouse button is held: never in the middle of a drag or a resize.
    func picturePane(pixelWidth: Int) {
        guard pixelWidth > 0 else { return }
        let step = PictureDecoder.width(forPane: pixelWidth)
        widthWait?.cancel()
        widthWait = nil
        guard step != decodeWidth else { return }
        if cache.isEmpty && !decoding { decodeWidth = step; return }
        widthWait = Task { [weak self] in
            repeat {
                try? await Task.sleep(nanoseconds: 350_000_000)
                if Task.isCancelled { return }
            } while NSEvent.pressedMouseButtons != 0
            self?.use(width: step)
        }
    }

    private func use(width: Int) {
        guard width != decodeWidth else { return }
        decodeWidth = width
        // The picture on screen stays until the new one is ready.
        cache = [:]
        if !playing { decodeAround() }
    }

    private func decodeAround() {
        guard !decoding, let timeline, let source else { return }
        decoding = true
        let target = wanted, current = generation, decoder = helpers, width = decodeWidth
        // Pictures the file hides cannot be decoded, so start at the first that can.
        let first = timeline.visible(from: max(target - 24, 0)) ?? max(target - 24, 0)
        let number = min(timeline.count - first, 56)
        Task {
            let images = await Task.detached(priority: .userInitiated) {
                PictureDecoder.decode(source, timeline: timeline, from: first, count: number, width: width, in: decoder)
            }.value
            guard current == generation, width == decodeWidth else {
                decoding = false
                // A newer clip, or another picture width, may have been waiting for this older work to finish.
                if cache[wanted] == nil { decodeAround() }
                return
            }
            for (offset, data) in images.enumerated() { cache[first + offset] = data }
            cache = PictureCache.trimmed(cache, around: wanted)
            decoding = false
            if let data = cache[wanted] { picture = NSImage(data: data) }
            if timeline.pictures[wanted].hidden {
                picture = nil
                problem = "This file hides this picture. It plays from a later one."
                if wanted != target { decodeAround() }
                return
            }
            if images.isEmpty { problem = "This part of the clip could not be shown." } else { problem = "" }
            if wanted != target && cache[wanted] == nil { decodeAround() }
        }
    }

    func togglePlay() {
        guard playing else { return play() }
        stop()
        // Show exactly the frame the counter names.
        show(frame)
    }

    private func play() {
        guard let timeline, let source else { return }
        if frame >= timeline.count - 1 { frame = 0 }
        let player = Playback()
        playback = player
        playing = true
        playStart = frame
        shown = 0
        playTime = nil
        player.start(source, timeline: timeline, from: frame, muted: muted, width: decodeWidth)
        clock = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
    }

    private func tick() {
        guard playing, let timeline, let playback else { return }
        if playTime == nil {
            guard playback.hasPictures else { return }
            playTime = Date()
        }
        let elapsed = Date().timeIntervalSince(playTime!)
        let due = timeline.frame(atOrBefore: timeline.time(of: playStart) + elapsed) - playStart + 1
        guard due > shown else { return }
        // The counter follows the pictures actually taken, so it never runs ahead of what is on screen.
        let (data, taken, finished) = playback.take(due - shown)
        if let data {
            shown += taken
            frame = min(playStart + shown - 1, timeline.count - 1)
            picture = NSImage(data: data)
        }
        if finished || frame >= timeline.count - 1 {
            stop()
            show(frame)
        }
    }

    func stop() {
        clock?.invalidate()
        clock = nil
        playback?.stop()
        playback = nil
        playing = false
    }

    func close() {
        stop()
        widthWait?.cancel()
        helpers.end()
        generation += 1
        source = nil
        timeline = nil
        cache = [:]
    }
}

/// The size of the black area a player draws its picture in, in points.
struct PicturePaneKey: PreferenceKey {
    static let defaultValue = CGSize.zero
    static func reduce(value: inout CGSize, nextValue: () -> CGSize) {
        let next = nextValue()
        if next != .zero { value = next }
    }
}

extension View {
    /// Tells the views above how big this picture area is.
    func reportsPicturePane() -> some View {
        background(GeometryReader { box in Color.clear.preference(key: PicturePaneKey.self, value: box.size) })
    }
}

/// Passes the width of the picture area, in screen pixels, to the player that decodes the pictures.
private struct PictureWidthFeed: ViewModifier {
    let model: TrimModel
    @Environment(\.displayScale) private var scale
    @State private var points: CGFloat = 0

    private func send(_ width: CGFloat, _ scale: CGFloat) {
        let pixels = Int((width * scale).rounded())
        Task { @MainActor in model.picturePane(pixelWidth: pixels) }
    }

    func body(content: Content) -> some View {
        content
            .onPreferenceChange(PicturePaneKey.self) { size in
                let width = size.width
                Task { @MainActor in
                    points = width
                    send(width, scale)
                }
            }
            .onChange(of: scale) { send(points, $0) }
    }
}

extension View {
    /// Keeps `model` told how wide the picture area inside this view is.
    func feedsPictureWidth(to model: TrimModel) -> some View { modifier(PictureWidthFeed(model: model)) }
}

/// A line of changing text that keeps the width of its widest form, so that the row it is in does not rearrange itself
/// while the person steps through a file.
struct SteadyText: View {
    let shown: String
    let widest: String

    var body: some View {
        ZStack(alignment: .leading) {
            Text(widest).hidden().accessibilityHidden(true)
            Text(shown)
        }
        .monospacedDigit()
        .fixedSize()
    }
}

/// The window the player is shown in.
final class HostWindow { weak var window: NSWindow? }

private struct WindowReader: NSViewRepresentable {
    let host: HostWindow

    private final class Reader: NSView {
        var host: HostWindow?
        override func viewDidMoveToWindow() { host?.window = window }
    }

    func makeNSView(context: Context) -> NSView {
        let view = Reader()
        view.host = host
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}
}

/// How big the trim player opens (D-139): about 70% of the visible screen, at most 2400 × 1500 points, never below the
/// 900 × 720 it opened at before.
enum TrimPlayerOpening {
    static let minimum = CGSize(width: 720, height: 600)
    static let ideal = CGSize(width: 900, height: 720)
    static let screenShare: CGFloat = 0.7
    static let largest = CGSize(width: 2400, height: 1500)
}

/// The window sheet in which one clip is played and trimmed.
struct TrimPlayerView: View {
    let clips: [JoinClip]
    @State var selected: UUID
    /// "time" or "frames", matching the Joining tab.
    let unit: String
    /// The kind of file the join will write: "mkv", "mp4" or "mov".
    let destinationExtension: String
    let values: (UUID) -> (start: String, end: String)
    let apply: (UUID, String?, String?) -> Void
    /// The start method asked for this section ("" for the setting's), and a way to change it.
    var method: (UUID) -> String = { _ in "" }
    var chooseMethod: (UUID, String) -> Void = { _, _ in }
    let done: () -> Void

    @StateObject private var model = TrimModel()
    @State private var monitor: Any?
    @State private var host = HostWindow()

    private var position: Int { clips.firstIndex { $0.id == selected } ?? 0 }
    private var clip: URL { clips[position].url }

    /// Seconds for a typed start or end, or nil when blank or unreadable.
    private func seconds(_ text: String, end: Bool, _ timeline: ClipTimeline) -> Double? {
        let value = text.trimmingCharacters(in: .whitespaces)
        if value.isEmpty { return nil }
        if unit == "frames" {
            guard let number = Int(value), number >= 1, number <= timeline.count else { return nil }
            let picture = timeline.pictures[number - 1]
            return picture.time - timeline.origin + (end ? picture.duration : 0)
        }
        let parts = value.split(separator: ":").map { Double($0) }
        guard !parts.contains(nil) else { return nil }
        return parts.reduce(0) { $0 * 60 + ($1 ?? 0) }
    }

    private func setStart() {
        guard let timeline = model.timeline else { return }
        let value = unit == "frames" ? String(model.frame + 1)
            : ClipTimeline.label(timeline.time(of: model.frame))
        apply(selected, model.frame == 0 ? "" : value, nil)
    }

    private func setEnd() {
        guard let timeline = model.timeline else { return }
        // The chosen picture is included, so a time marks the moment it ends.
        let picture = timeline.pictures[model.frame]
        let value = unit == "frames" ? String(model.frame + 1)
            : ClipTimeline.label(picture.time - timeline.origin + picture.duration)
        apply(selected, nil, model.frame == timeline.count - 1 ? "" : value)
    }

    private func go(_ offset: Int) {
        let next = position + offset
        guard clips.indices.contains(next) else { return }
        let previous = clip
        selected = clips[next].id
        // Another section of the same file needs no second reading.
        if clips[next].url != previous { model.load(clips[next].url) }
    }

    private func handle(_ event: NSEvent) -> Bool {
        // After a time is typed and sent with Return, focus goes back to the window so that the player's own keys work
        // again at once (#68). The field still receives the Return that applies the time.
        if let window = host.window, event.window === window, NSApp.modalWindow == nil,
           window.firstResponder is NSTextView, event.keyCode == 36 || event.keyCode == 76 {
            DispatchQueue.main.async { window.makeFirstResponder(nil) }
            return false
        }
        // Keys meant for another window, an alert or a text field are left alone.
        guard let window = host.window, event.window === window, NSApp.modalWindow == nil,
              !(window.firstResponder is NSTextView) else { return false }
        let shift = event.modifierFlags.contains(.shift)
        let option = event.modifierFlags.contains(.option)
        if event.modifierFlags.contains(.command) || event.modifierFlags.contains(.control) { return false }
        switch event.keyCode {
        case 49: model.togglePlay()
        case 123: if option { model.jump(seconds: -1) } else { model.step(shift ? -10 : -1) }
        case 124: if option { model.jump(seconds: 1) } else { model.step(shift ? 10 : 1) }
        case 126: model.keyframe(forward: true)
        case 125: model.keyframe(forward: false)
        case 115: model.show(0)
        case 119: model.show(Int.max)
        default:
            switch event.charactersIgnoringModifiers?.lowercased() {
            case "i": setStart()
            case "o": setEnd()
            case ",": model.step(-1)
            case ".": model.step(1)
            default: return false
            }
        }
        return true
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Button { go(-1) } label: { Image(systemName: "chevron.left") }
                    .disabled(position == 0).help("Previous clip")
                Button { go(1) } label: { Image(systemName: "chevron.right") }
                    .disabled(position >= clips.count - 1).help("Next clip")
                Text("Clip \(position + 1) of \(clips.count): \(clip.lastPathComponent)")
                    .font(.headline).lineLimit(1).truncationMode(.middle).help(clip.path)
                Spacer()
                Button("Done") { done() }.keyboardShortcut(.cancelAction)
            }
            ZStack {
                Color.black
                if let picture = model.picture {
                    Image(nsImage: picture).resizable().scaledToFit()
                } else if model.problem.isEmpty {
                    VStack { ProgressView("Reading the clip…"); ElapsedNote(what: "Reading") }.colorScheme(.dark)
                }
                if !model.problem.isEmpty { Text(model.problem).foregroundStyle(.white).padding() }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .reportsPicturePane()
            .accessibilityLabel("Clip picture")
            if let timeline = model.timeline {
                controls(timeline)
            }
        }
        .padding(16)
        .feedsPictureWidth(to: model)
        .resizableSheet(minWidth: TrimPlayerOpening.minimum.width, minHeight: TrimPlayerOpening.minimum.height,
                        idealWidth: TrimPlayerOpening.ideal.width, idealHeight: TrimPlayerOpening.ideal.height,
                        autosaveName: "trimPlayer", screenShare: TrimPlayerOpening.screenShare,
                        largestDefault: TrimPlayerOpening.largest)
        .background(WindowReader(host: host))
        .onAppear {
            model.load(clip)
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                handle(event) ? nil : event
            }
        }
        .onDisappear {
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
            model.close()
        }
    }

    /// What the join will really keep, as frames and times, with a way to make an inexact start exact.
    @ViewBuilder
    private func cutSummary(_ timeline: ClipTimeline, start: Double?, end: Double?) -> some View {
        let own = method(selected)
        let asked = own.isEmpty ? StartChoice.setting(forExtension: destinationExtension) : own
        let method = timeline.startMethod(start: start, end: end, destinationExtension: destinationExtension,
                                          later: position > 0, prefer: asked)
        // The same allowance as startMethod's, for the difference between a typed time and a picture's own.
        let wanted = start.map { timeline.frame(atOrBefore: $0 + 0.0005) } ?? 0
        // A section with an exact start is seen from the chosen picture.
        let exact = method.exactMessage
        let from = exact != nil ? timeline.time(of: wanted) : timeline.cutStart(start)
        let to = timeline.cutEnd(end, start: start)
        let first = timeline.frame(atOrBefore: from), last = timeline.frame(atOrBefore: to - 0.001)
        let wantedLast = end.map { timeline.frame(atOrBefore: $0 - 0.001) } ?? timeline.count - 1
        Text("The join will keep frames \(first + 1) to \(last + 1) (\(ClipTimeline.label(from)) to "
             + "\(ClipTimeline.label(to))).")
            .monospacedDigit()
        if let exact {
            Text(exact).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        startMenu(timeline, start: start, end: end, current: method)
        if first == wanted && last == wantedLast {
            if exact == nil {
                Text("Exactly the frames you chose, without re-encoding.").font(.caption).foregroundStyle(.secondary)
            }
        } else {
            if first != wanted, case .keyframe(let message) = method {
                HStack {
                    Text(message).font(.caption).foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                    if let next = timeline.nextKeyframe(after: wanted) {
                        Button("Start at Frame \(next + 1) Instead") {
                            apply(selected, unit == "frames" ? String(next + 1)
                                  : ClipTimeline.label(timeline.time(of: next)), nil)
                            model.show(next)
                        }
                        .controlSize(.small)
                    }
                }
            }
            if last != wantedLast {
                Text("This video stores pictures out of order here, so the end is \(last - wantedLast) frame(s) later.")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
    }

    /// The "Start method" menu: Automatic, and each method that can be used for this cut as it stands.
    @ViewBuilder
    private func startMenu(_ timeline: ClipTimeline, start: Double?, end: Double?, current: StartMethod) -> some View {
        if case .copy = current {} else {
            let usable = StartChoice.all.filter { name in
                if name == "automatic" { return true }
                let found = timeline.startMethod(start: start, end: end, destinationExtension: destinationExtension,
                                                 later: position > 0, prefer: name)
                switch (name, found) {
                case ("lead-in", .leadIn), ("recompress", .recompress), ("keyframe", .keyframe): return true
                default: return false
                }
            }
            HStack {
                // A choice the menu no longer lists (the start was edited) shows as Automatic, so the picker never
                // holds a selection without a matching item. The stored choice is then cleared (see .task below).
                Picker("Start method", selection: Binding(get: { usable.contains(method(selected)) ? method(selected) : "" },
                                                          set: { chooseMethod(selected, $0) })) {
                    Text("Automatic (from Settings)").tag("")
                    ForEach(usable.filter { $0 != "automatic" }, id: \.self) { Text(StartChoice.title($0)).tag($0) }
                }
                .frame(maxWidth: 340)
                Text("For this section only.").font(.caption).foregroundStyle(.secondary)
            }
            // What the menu shows is what is sent: a stored choice that the menu no longer lists is cleared, so a
            // stale one is not sent while Automatic is shown (#195).
            .task(id: usable) {
                let stored = method(selected)
                if !stored.isEmpty && !usable.contains(stored) { chooseMethod(selected, "") }
            }
        }
    }

    private func position(_ timeline: ClipTimeline) -> some View {
        SteadyText(shown: "Frame \(model.frame + 1) of \(timeline.count) · \(ClipTimeline.label(timeline.time(of: model.frame)))"
                   + (timeline.pictures[model.frame].key ? " · keyframe" : ""),
                   widest: "Frame \(timeline.count) of \(timeline.count) · \(ClipTimeline.label(timeline.length)) · keyframe")
    }

    private var muteSwitch: some View {
        Toggle("Mute", isOn: $model.muted).toggleStyle(.checkbox).fixedSize()
            .help("Takes effect the next time you press Play")
    }

    private var transport: some View {
        Group {
            Button { model.keyframe(forward: false) } label: { Image(systemName: "backward.end.alt") }
                .help("Previous keyframe (down arrow)")
            Button { model.step(-10) } label: { Image(systemName: "gobackward.10") }
                .help("Back 10 frames (Shift-left arrow)")
            Button { model.step(-1) } label: { Image(systemName: "backward.frame") }
                .help("Back 1 frame (left arrow or comma)")
            Button { model.togglePlay() } label: { Image(systemName: model.playing ? "pause.fill" : "play.fill").frame(width: 28) }
                .help("Play or pause (Space)")
            Button { model.step(1) } label: { Image(systemName: "forward.frame") }
                .help("Forward 1 frame (right arrow or full stop)")
            Button { model.step(10) } label: { Image(systemName: "goforward.10") }
                .help("Forward 10 frames (Shift-right arrow)")
            Button { model.keyframe(forward: true) } label: { Image(systemName: "forward.end.alt") }
                .help("Next keyframe (up arrow)")
        }
    }

    private var markButtons: some View {
        Group {
            Button("Set Start (I)", action: setStart).fixedSize()
            Button("Set End (O)", action: setEnd).fixedSize()
        }
    }

    @ViewBuilder
    private func controls(_ timeline: ClipTimeline) -> some View {
        let chosen = values(selected)
        let start = seconds(chosen.start, end: false, timeline)
        let end = seconds(chosen.end, end: true, timeline)
        Slider(value: Binding(get: { Double(model.frame) }, set: { model.show(Int($0.rounded())) }),
               in: 0...Double(max(timeline.count - 1, 1)))
            .accessibilityLabel("Position in clip")
        // One line when the window is wide enough, so that the picture gets the height; else two (D-139).
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) {
                transport
                position(timeline)
                muteSwitch
                Spacer()
                markButtons
            }
            VStack(alignment: .leading, spacing: 10) {
                HStack { position(timeline); Spacer(); muteSwitch }
                HStack(spacing: 8) { transport; Spacer(); markButtons }
            }
        }
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Start: \(chosen.start.isEmpty ? "beginning of clip" : chosen.start)").monospacedDigit()
                if !chosen.start.isEmpty {
                    Button("Go") { if let start { model.show(timeline.frame(atOrBefore: start)) } }.disabled(start == nil)
                    Button("Clear") { apply(selected, "", nil) }
                }
                Spacer()
                Text("End: \(chosen.end.isEmpty ? "end of clip" : chosen.end)").monospacedDigit()
                if !chosen.end.isEmpty {
                    Button("Go") { if let end { model.show(timeline.frame(atOrBefore: end - 0.001)) } }.disabled(end == nil)
                    Button("Clear") { apply(selected, nil, "") }
                }
            }
            if let start, let end, end <= start {
                Text("The end must be after the start.").foregroundStyle(.red)
            } else {
                cutSummary(timeline, start: start, end: end)
            }
            Text("Keys: Space play · ← → one frame · Shift ten frames · Option one second · ↑ ↓ keyframes · "
                 + "Home and End · I start · O end")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }
}
