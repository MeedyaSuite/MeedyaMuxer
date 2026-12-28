// Play a join clip, step through it frame by frame and choose where it starts and ends.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pictures and sound are decoded by FFmpeg, so every file the app can join can be previewed, and
// frames are counted exactly as the join counts them.
//
// How this file fits the project: it holds the whole "trim player" that opens as a sheet from the
// Joining tab. The user picks a clip in the join list, steps or plays through it, and marks where the
// kept section starts and ends ("Set Start (I)" and "Set End (O)"). The pieces, from the bottom up:
//   - MediaTools, HelperGroup: find the FFmpeg tools and make sure every tool the player starts is
//     ended again, so none outlives the window or the app.
//   - StartChoice, PictureShapeChoice: the user's settings for how a section starts and what an MKV
//     says when the picture shape changes.
//   - VideoFacts, StartMethod, ClipTimeline: what FFprobe says about a clip (every picture, which are
//     keyframes, which are hidden) and a preview of the cut the join (src/engine/remux_helper.py and
//     src/engine/exact_starts.py) will really make.
//   - PictureDecoder, PictureCache, Playback, TrimModel: decode pictures and sound with FFmpeg and
//     drive the display, the stepping and the playing.
//   - The small SwiftUI helpers and TrimPlayerView: the window itself, its keys and its controls.
// The main entry point is TrimPlayerView, created by the Joining tab. The same code is built into
// the test programs tests/trim_player_check.swift and tests/start_method_check.swift (see
// tests/test_trim_player.py), so the non-window parts must keep working without a window.
//
// FFmpeg reference: https://ffmpeg.org/ffmpeg.html and https://ffmpeg.org/ffprobe.html

// AppKit supplies NSImage, NSEvent, NSView and NSWindow.
import AppKit
// AVFoundation supplies AVAudioEngine and friends, used only to play the decoded sound.
import AVFoundation
// SwiftUI supplies the views and the property wrappers used below.
import SwiftUI

/// One entry in the join list. The same file may appear in several entries, each with its own section.
///
/// The `id` is made fresh for each entry (not taken from the file), which is what lets the same file
/// be listed twice with a different start and end for each. It is Hashable so it can be used in sets
/// and as a SwiftUI list identity.
struct JoinClip: Identifiable, Hashable {
    // A new random identity for every entry; two entries for one file therefore differ.
    let id = UUID()
    // The file this entry plays.
    let url: URL
}

/// Finds FFmpeg the way the worker does (D-434): the installed pair in the same folders, and the app's own LGPL pair in
/// Contents/MacOS, chosen by the "FFmpeg to use" setting and the same rule (see FFmpegSide). ffmpeg and ffprobe always come
/// from the same side, so the preview and the join use the same FFmpeg.
enum MediaTools {
    /// The FFmpeg input option that names the format of a camcorder file outright (D-510).
    ///
    /// Camcorder `.MOD` and `.EVOB` files are MPEG program streams; JVC `.TOD` files are MPEG-2 transport streams (D-511). A
    /// full FFmpeg also reads tracker music, whose files end in `.mod`, so FFmpeg must never guess from these names. The worker does the same in src/engine/input_format.py.
    ///
    /// - Parameter file: the input file.
    /// - Returns: `["-f", "mpeg"]` for `.mod` and `.evob`, `["-f", "mpegts"]` for `.tod` (any letter case), else an empty list.
    static func inputFormat(for file: URL) -> [String] {
        // The three names are compared in lower case; .tod is a transport stream, the others program streams.
        switch file.pathExtension.lowercased() {
        case "mod", "evob": return ["-f", "mpeg"]
        case "tod": return ["-f", "mpegts"]
        default: return []
        }
    }

    /// The installed program in the folders the worker searches ("full" Homebrew build first, since it has the most decoders).
    private static func installed(_ name: String) -> URL? {
        // The folders in priority order, the same list as INSTALLED_DIRECTORIES in src/engine/ffmpeg_choice.py.
        ["/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin", "/opt/homebrew/bin",
         "/usr/local/bin", "/usr/bin", "/opt/homebrew/opt/ffmpeg/bin", "/usr/local/opt/ffmpeg/bin"]
            // Turn each folder path into the URL of the wanted program inside it.
            .map { URL(fileURLWithPath: $0).appendingPathComponent(name) }
            // Keep the first one that exists and may be run; `first` stops at the first hit.
            .first { FileManager.default.isExecutableFile(atPath: $0.path) }
    }

    /// The app's own copy in Contents/MacOS, or nil when this build carries none: the private Plus pair
    /// (ffmpeg-fdk and ffprobe-fdk) when both are there (D-436), else the public ffmpeg-lgpl / ffprobe-lgpl.
    private static func bundled(_ name: String) -> URL? {
        // The app bundle's own folder for programs.
        let folder = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS")
        // The Plus pair counts only when both of its programs can be run.
        let plus = FFmpegSide.plusSuffix(inFolder: folder)
        // The public pair is the fallback.
        let file = folder.appendingPathComponent("\(name)-\(plus ? "fdk" : "lgpl")")
        return FileManager.default.isExecutableFile(atPath: file.path) ? file : nil
    }

    /// The program called `name` from the side the setting and the rule choose, or nil when nothing is available.
    ///
    /// - Parameter name: the program's file name, for example "ffmpeg" or "ffprobe".
    /// - Returns: the full URL of the program, or nil if neither the installed nor the bundled FFmpeg has it.
    static func find(_ name: String) -> URL? {
        // Other programs are only looked for in the installed folders.
        guard name == "ffmpeg" || name == "ffprobe" else { return installed(name) }
        // A side counts only when it holds both programs.
        let mine = installed("ffprobe") == nil ? nil : installed("ffmpeg")
        let theirs = bundled("ffprobe") == nil ? nil : bundled("ffmpeg")
        // Neither side is complete: the single program from wherever it is, never a mix of a pair.
        if mine == nil && theirs == nil { return installed(name) ?? bundled(name) }
        // The abilities of each complete side (nil for a missing side).
        let side = FFmpegSide.decide(installed: mine.map { FFmpegSide.abilities(of: $0) },
                                     bundled: theirs.map { FFmpegSide.abilities(of: $0) },
                                     choice: FFmpegChoiceSetting.selected)
        return side == "installed" ? installed(name) : bundled(name)
    }
}

/// The FFmpeg tools one part of the trim player has started, so that none outlives what asked for it.
///
/// They write only to a pipe, so ending one at once loses nothing. A polite request to stop is not enough:
/// FFmpeg that is waiting for its pipe to be read does not act on it. Ending the tool also ends the read
/// waiting on it, so a pipe is never closed under the thread that reads it.
///
/// Every group also registers its tools in one shared list so that `quit()` can end all of them when
/// the app quits. All access to the lists and flags goes through one lock, which is why the class is
/// marked `@unchecked Sendable` (the compiler cannot see the locking, so we promise it is safe).
/// Process reference: https://developer.apple.com/documentation/foundation/process
final class HelperGroup: @unchecked Sendable {
    // One lock shared by every group, because the `running` list and `quitting` flag are shared too.
    private static let lock = NSLock()
    /// Every tool still running, for quitting.
    // The shared list of every tool any group has started, used only by `quit()`.
    private static var running: [Process] = []
    // Set once the app is quitting, so that no new tool may start afterwards.
    private static var quitting = false
    // The tools this group started, so that `end()` can stop exactly these.
    private var processes: [Process] = []
    // Set by `end()`, so a group that was ended refuses any later start.
    private var ended = false

    /// Start a tool, unless this group has been ended or the app is quitting.
    ///
    /// The start happens while the lock is held, so `end()` and `quit()` cannot run between the check
    /// and the launch and miss the new tool.
    ///
    /// - Parameter process: a configured but not yet started `Process`.
    /// - Throws: `TrimError` ("The preview was stopped.") when the group is ended or the app is
    ///   quitting; also whatever `Process.run()` throws when the program cannot be launched.
    func start(_ process: Process) throws {
        // Take the shared lock; `defer` releases it on every way out of the function, including a throw.
        Self.lock.lock(); defer { Self.lock.unlock() }
        // Refuse to start anything once this group was ended or the app is quitting.
        guard !ended, !Self.quitting else { throw TrimError("The preview was stopped.") }
        // Launch the program (this throws if it cannot be started, and then nothing is recorded).
        try process.run()
        // Remember it in this group so `end()` can stop it.
        processes.append(process)
        // Forget finished tools in the shared list first, so the list does not grow for ever.
        Self.running.removeAll { !$0.isRunning }
        // Add it to the shared list so `quit()` can stop it too.
        Self.running.append(process)
    }

    /// End this group's tools and start no more.
    ///
    /// Side effects: sends SIGKILL to every tool of this group that is still running.
    func end() {
        // Take the shared lock for the whole change; `defer` releases it on exit.
        Self.lock.lock(); defer { Self.lock.unlock() }
        // From now on `start` refuses to launch anything for this group.
        ended = true
        // Kill each tool; `Self.endNow` is passed as a function value, not called here.
        processes.forEach(Self.endNow)
        // The list is no longer needed; the shared `running` list is pruned lazily by `start`.
        processes = []
    }

    /// End every group's tools, for quitting the app.
    ///
    /// Side effects: after this, no group can start a tool for the rest of the app's life.
    static func quit() {
        // Take the shared lock (this is a static function, so it uses the static lock directly).
        lock.lock(); defer { lock.unlock() }
        // Block every later start.
        quitting = true
        // Kill every tool any group has started that is still running.
        running.forEach(endNow)
        // Empty the shared list.
        running = []
    }

    /// Kills one tool at once if it is still running.
    ///
    /// SIGKILL is used because FFmpeg waiting on a full pipe ignores a polite terminate request.
    /// - Parameter process: the tool to end.
    private static func endNow(_ process: Process) {
        // `kill` is the C system call; SIGKILL cannot be caught, so the tool dies immediately.
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }

    /// A group that is released (for example when its owner goes away) ends its tools, so none is orphaned.
    deinit { end() }
}

/// How the user asked sections to start: in Settings, for MP4 and MOV and for MKV, and for one section in the
/// player. A stored value that is missing means "automatic" (src/engine/exact_starts.py, docs/plans/exact-starts.md 4.11).
///
/// The four values are "automatic" (the app decides), "lead-in" (keep hidden pictures before the start),
/// "recompress" (re-encode the few pictures from the start to the next keyframe without loss) and
/// "keyframe" (start early, at the keyframe before). See `StartMethod` for what each does.
enum StartChoice {
    // The UserDefaults key (saved settings) for MP4 and MOV output.
    static let mp4Key = "exactStartsMP4"
    // The UserDefaults key for MKV output.
    static let mkvKey = "exactStartsMKV"
    // Every valid stored value; anything else is treated as "automatic".
    static let all = ["automatic", "lead-in", "recompress", "keyframe"]

    /// The name a person reads for a choice.
    ///
    /// - Parameter choice: one of `all`.
    /// - Returns: the menu wording; an unknown value reads as "Automatic".
    static func title(_ choice: String) -> String {
        // A switch over the string picks the wording; `default` also covers "automatic".
        switch choice {
        // The stored value 'lead-in' reads as this.
        case "lead-in": return "Hidden lead-in"
        // The stored value 'recompress' reads as this.
        case "recompress": return "Re-compression"
        // The stored value 'keyframe' reads as this.
        case "keyframe": return "Keyframe start"
        // 'automatic' and any unknown value read as Automatic.
        default: return "Automatic"
        }
    }

    /// The setting for a kind of output file.
    ///
    /// - Parameter kind: the output file's extension, such as "mkv", "mp4" or "mov" (any capitals).
    /// - Returns: one of `all`; "automatic" when nothing is stored or the stored text is not valid.
    static func setting(forExtension kind: String) -> String {
        // MP4 and MOV share one setting; every other extension (MKV, WebM) uses the MKV setting.
        let key = ["mp4", "mov"].contains(kind.lowercased()) ? mp4Key : mkvKey
        // Read the saved text; a missing value becomes "automatic" with the `??` default operator.
        let stored = UserDefaults.standard.string(forKey: key) ?? "automatic"
        // Guard against an old or damaged value by accepting only the known ones.
        return all.contains(stored) ? stored : "automatic"
    }
}

/// What an MKV declares when a recording changes picture shape (D-049, docs/plans/run-plan.md P33). MP4 and MOV
/// keep every shape, so this applies to MKV and WebM only. A stored value that is missing or unknown means
/// "longest", so settings written before this one existed behave as the default.
enum PictureShapeChoice {
    // The UserDefaults key under which the choice is saved.
    static let key = "pictureShapeChoice"
    // The valid stored values: the longest-running shape, the first shape, or ask for each file.
    static let all = ["longest", "first", "ask"]

    /// The name a person reads for a choice.
    ///
    /// - Parameter choice: one of `all`.
    /// - Returns: the menu wording; an unknown value reads as the default, "Longest-running part".
    static func title(_ choice: String) -> String {
        // Pick the wording for each stored value; `default` covers "longest" and anything unknown.
        switch choice {
        // The stored value 'first' reads as this.
        case "first": return "First part"
        // The stored value 'ask' reads as this.
        case "ask": return "Ask for each file"
        // 'longest' and any unknown value read as this.
        default: return "Longest-running part"
        }
    }

    /// The setting in force, from what is stored.
    ///
    /// - Parameter stored: the saved text; the default argument reads it from UserDefaults at call time.
    /// - Returns: one of `all`; "longest" when the value is missing or not valid (D-049).
    static func setting(stored: String? = UserDefaults.standard.string(forKey: key)) -> String {
        // flatMap on an Optional runs only when a value exists; keep it if valid, else nil; then `??` defaults.
        stored.flatMap { all.contains($0) ? $0 : nil } ?? "longest"
    }

    /// What the worker is told for a file: "longest", "first" or "choose:N" for the Nth shape in its list.
    /// "ask" with no answer to follow means the default.
    ///
    /// - Parameter choice: the setting, or "choose:N" once the user answered the question for this file.
    /// - Parameter shapes: how many picture shapes the file has, to check that N is in range.
    /// - Returns: the text passed to the worker; a bad or out-of-range "choose:N" falls back to "longest".
    static func forWorker(_ choice: String, shapes: Int) -> String {
        // An answered question looks like "choose:2".
        if choice.hasPrefix("choose:") {
            // Drop the 7 characters of "choose:" and read the rest as a number; unreadable becomes 0.
            let number = Int(choice.dropFirst(7)) ?? 0
            // Keep the answer only if it names a shape that exists (1 up to `shapes`, at least 1).
            return (1...max(shapes, 1)).contains(number) ? choice : "longest"
        }
        // "first" passes through; "longest" and an unanswered "ask" both mean the longest-running shape.
        return choice == "first" ? "first" : "longest"
    }
}

/// What the choice of how a section starts depends on, as far as the player can read it.
///
/// It is filled from FFprobe's stream list (see `init(streams:)`) and used by
/// `ClipTimeline.startMethod` to decide which start methods are possible for this clip.
struct VideoFacts {
    // FFmpeg's codec name for the first real video stream, such as "h264" or "hevc".
    var codec = ""
    // FFmpeg's pixel format name such as "yuv420p10le" (4:2:0 colour, 10 bits, little-endian).
    var pixelFormat = ""
    // "progressive", "tt", "bb" and so on; nil when FFprobe did not say.
    var fieldOrder: String?
    /// The size of the pictures, in pixels, which says how much room re-compressing some would need.
    // Picture width in pixels; 0 until FFprobe says.
    var width = 0
    // Picture height in pixels; 0 until FFprobe says.
    var height = 0
    /// FFmpeg says the video has B-frames.
    // Set from FFprobe's reorder depth; B-frames are pictures predicted from both earlier and later ones.
    var hasBFrames = false
    /// The first sound a join cannot line up around hidden pictures, by the name the app gives it.
    // Display name of the first audio stream a join cannot line up, or nil when there is none.
    var unlinedSound: String?
    /// The clip has PCM sound, which a join can place around hidden pictures in its first section only.
    // True when any audio stream is uncompressed PCM.
    var pcmSound = false
    /// The first sound MKVToolNix does not append, which an exact start in MKV needs.
    // Display name of the first audio stream MKVToolNix cannot append, or nil when there is none.
    var unappendedSound: String?

    /// Sound that stops an exact start in MKV (src/engine/remux_helper.py, append_obstacle), by the name the app gives it.
    ///
    /// - Parameter codec: FFmpeg's audio codec name.
    /// - Returns: "PCM", "FLAC" or "VORBIS" for the sounds MKVToolNix cannot append; nil for any other.
    static func unappended(_ codec: String) -> String? {
        // Every PCM variant (pcm_s16le, pcm_s24le, ...) is reported under the one name "PCM".
        if codec.hasPrefix("pcm_") { return "PCM" }
        // FLAC and Vorbis are named by their upper-cased codec name; everything else is not an obstacle.
        return ["flac", "vorbis"].contains(codec) ? codec.uppercased() : nil
    }

    /// Sound whose packets an MP4 or MOV join can place (src/engine/remux_helper.py, can_line_up).
    ///
    /// - Parameter codec: FFmpeg's audio codec name.
    /// - Returns: nil when the sound can be lined up; otherwise the name to show the user for the sound
    ///   that cannot ("TrueHD", "Opus", or the upper-cased codec name with underscores as spaces).
    static func unlined(_ codec: String) -> String? {
        // These codecs (and every PCM variant) have packets the join can place, so they are no obstacle.
        if ["aac", "mp3", "mp2", "ac3", "eac3", "dts"].contains(codec) || codec.hasPrefix("pcm_") { return nil }
        // Friendly names for two known cases; any other codec is shown in capitals with spaces for "_".
        return ["truehd": "TrueHD", "opus": "Opus"][codec] ?? codec.uppercased().replacingOccurrences(of: "_", with: " ")
    }
}

/// The reading of FFprobe's JSON lives in an extension so the struct keeps its automatic memberwise init.
extension VideoFacts {
    /// Read from FFprobe's description of a clip's streams.
    ///
    /// Anything FFprobe left out, or JSON that cannot be read at all, leaves the defaults in place
    /// (empty codec, no sound obstacles), so a bad description never stops the player.
    ///
    /// - Parameter json: the output of `ffprobe -of json -show_entries stream=...` (see `ClipTimeline.read`).
    /// JSONDecoder reference: https://developer.apple.com/documentation/foundation/jsondecoder
    init(streams json: String) {
        // Start from the defaults of every stored property (required before a struct init may use `self`).
        self.init()
        /// A private shape that mirrors just the JSON fields we need; Decodable lets JSONDecoder fill it.
        struct Described: Decodable {
            /// One stream entry of FFprobe's list.
            struct Stream: Decodable {
                /// Side data entries (for example HDR metadata); declared because the query asks for them.
                struct Side: Decodable { let side_data_type: String? }
                // "video", "audio", "subtitle" and so on.
                let codec_type: String?
                // FFmpeg's codec name for this stream, such as 'h264' or 'aac'.
                let codec_name: String?
                // The pixel format name, such as 'yuv420p'; only present for video.
                let pix_fmt: String?
                // Interlacing, such as 'progressive'; only present for video.
                let field_order: String?
                // Picture width in pixels; only present for video.
                let width: Int?
                // Picture height in pixels; only present for video.
                let height: Int?
                // FFprobe reports this as 0 or 1 (or a count), not true or false.
                let has_b_frames: Int?
                // Flags such as "attached_pic" (1 when a still cover picture is stored as a video stream).
                let disposition: [String: Int]?
                // HDR and similar side data; decoded but not otherwise used here.
                let side_data_list: [Side]?
            }
            // The top-level JSON key "streams" holds the array of streams.
            let streams: [Stream]
        }
        // Decode; `try?` turns any error into nil, and the guard then leaves the defaults and returns.
        guard let found = try? JSONDecoder().decode(Described.self, from: Data(json.utf8)) else { return }
        // Find the first real video stream, skipping a cover picture stored as a video stream.
        if let video = found.streams.first(where: {
            $0.codec_type == "video" && $0.disposition?["attached_pic"] != 1
        }) {
            // Copy each fact, using a safe default for anything missing.
            codec = video.codec_name ?? ""
            // Pixel format, or empty when FFprobe did not say.
            pixelFormat = video.pix_fmt ?? ""
            // Interlacing, or nil when FFprobe did not say.
            fieldOrder = video.field_order
            // Width in pixels, or 0 when missing.
            width = video.width ?? 0
            // Height in pixels, or 0 when missing.
            height = video.height ?? 0
            // B-frames are present when FFprobe's reorder depth is above zero.
            hasBFrames = (video.has_b_frames ?? 0) > 0
        }
        // True when any audio stream is PCM (uncompressed) sound.
        pcmSound = found.streams.contains { $0.codec_type == "audio" && ($0.codec_name ?? "").hasPrefix("pcm_") }
        // The first audio stream, in file order, that an MP4 or MOV join cannot line up (nil if none).
        unlinedSound = found.streams.filter { $0.codec_type == "audio" }
            .compactMap { VideoFacts.unlined($0.codec_name ?? "") }.first  // first match in file order
        // The first audio stream, in file order, that MKVToolNix cannot append (nil if none).
        unappendedSound = found.streams.filter { $0.codec_type == "audio" }
            .compactMap { VideoFacts.unappended($0.codec_name ?? "") }.first  // first match in file order
    }
}

/// How a section from a chosen start will begin. Frame numbers in the messages count from 1.
///
/// Each case that is not `copy` carries the sentence shown to the user in the player. Enum reference:
/// https://docs.swift.org/swift-book/documentation/the-swift-programming-language/enumerations/
enum StartMethod: Equatable {
    /// On the chosen picture, which is a keyframe.
    // A start on a keyframe needs nothing special.
    case copy
    /// On the chosen picture, with this many pictures before it kept and hidden.
    // Carries the number of hidden pictures kept before the start, and the sentence to show.
    case leadIn(Int, String)
    /// On the chosen picture, by encoding this many pictures from it again without loss.
    // Carries the number of pictures to re-encode, and the sentence to show.
    case recompress(Int, String)
    /// Earlier, at the keyframe before, and why.
    // Carries the sentence that says why the start moved to the keyframe before.
    case keyframe(String)

    /// What the join does to start on the chosen picture, or nil where it needs to do nothing or cannot.
    ///
    /// Returns the explanation for `leadIn` and `recompress` (the two methods that give an exact
    /// start); nil for `copy` (nothing to do) and `keyframe` (the start is not exact).
    var exactMessage: String? {
        // Pattern-match each case; the underscore-free `let message` binds the sentence stored with it.
        switch self {
        // These two give an exact start; return the sentence stored with the case.
        case .leadIn(_, let message), .recompress(_, let message): return message
        // A copy or keyframe start has no exact-start message.
        case .copy, .keyframe: return nil
        }
    }
}

/// Every picture of a clip's video, in the order shown, and the cuts a join would really make.
///
/// Built from FFprobe's packet table by `read`. "Stored order" is the order pictures sit in the file
/// (decoding order); "shown order" is by time. With B-frames the two differ, which is why a cut at a
/// chosen time may need to begin earlier (at a keyframe) or end later than asked.
struct ClipTimeline {
    /// One picture's facts from the packet table.
    struct Picture {
        // When the picture is shown, in seconds, on the file's own clock.
        let time: Double
        // How long it stays on screen, in seconds.
        let duration: Double
        // True when it is a keyframe (a picture decodable without any earlier picture).
        let key: Bool
        /// The file marks this picture as not to be shown, such as a lead-in left by an earlier cut.
        // Starts false; set true for pictures the packet flags mark as discarded.
        var hidden = false
        /// Position in the stored (decoding) order.
        // The picture's position in stored (decoding) order.
        let stored: Int
        /// When the picture is shown, in whole nanoseconds on the file's own clock, worked out from the file's integer
        /// timestamp and the stream's time base (D-235, #390). Nil when the file gave no whole-number time.
        // Exact where `time` (FFprobe's six-place text read as a Double) is within half a microsecond.
        var exactNs: Int64? = nil
        /// How long the picture stays on screen, in whole nanoseconds, from the same integer values. Nil when unknown.
        var exactDurationNs: Int64? = nil
    }

    /// What `ClipTimeline.parsePackets` reads out of FFprobe's packet table (a pure function, so a check can feed it text).
    struct PacketTable {
        // One (time, duration, key) per packet in stored order, from FFprobe's decimal text; the same values `read` always used.
        var stored: [(Double, Double, Bool)] = []
        // Stored positions of packets flagged as not to be shown.
        var hidden: Set<Int> = []
        // For each stored packet, its exact (start, duration) in nanoseconds; nil when the file gave no whole-number time.
        var exact: [(start: Int64, duration: Int64)?] = []
    }

    /// Whole nanoseconds for a count of ticks of a clock of num/den seconds each, to the nearest nanosecond, a tie going to
    /// the even one as Python's `round` does in `chapters.seconds_to_ns`, so the app and the worker agree on every picture.
    ///
    /// - Parameters:
    ///   - ticks: the integer timestamp (may be negative).
    ///   - num: the time base's top number (1 for 1/24000).
    ///   - den: the time base's bottom number; must be above zero.
    /// - Returns: the nanoseconds, or nil when the arithmetic would overflow or `den` is not above zero.
    static func nanoseconds(ticks: Int64, num: Int64, den: Int64) -> Int64? {
        // A time base needs both numbers above zero.
        guard num > 0, den > 0 else { return nil }
        // Work on the size of the time and put the sign back at the end (half-even rounding is the same on both sides of zero).
        let negative = ticks < 0
        // `multipliedReportingOverflow` stops a silly time base from wrapping round.
        let product = ticks.magnitude.multipliedReportingOverflow(by: UInt64(num))
        guard !product.overflow else { return nil }
        // Whole seconds and the leftover part (in units of 1/den second): the leftover times a billion stays small.
        let whole = product.partialValue / UInt64(den), rest = product.partialValue % UInt64(den)
        // The leftover as a fraction of a second, scaled to nanoseconds: rest * 1e9 / den, with the remainder deciding the tie.
        let scaled = rest.multipliedReportingOverflow(by: 1_000_000_000)
        guard !scaled.overflow else { return nil }
        var nanos = scaled.partialValue / UInt64(den)
        // Twice the remainder against den: above is round up, equal is a tie (go to the even number), below stays.
        let twice = (scaled.partialValue % UInt64(den)) * 2
        if twice > UInt64(den) || (twice == UInt64(den) && nanos % 2 == 1) { nanos += 1 }
        // Whole seconds in nanoseconds, then the leftover; refuse a total that does not fit.
        let seconds = whole.multipliedReportingOverflow(by: 1_000_000_000)
        guard !seconds.overflow, seconds.partialValue + nanos <= UInt64(Int64.max) else { return nil }
        let total = Int64(seconds.partialValue + nanos)
        return negative ? -total : total
    }

    /// Reads FFprobe's packet table (the text `read` asks for) into the pictures' times, durations, flags and exact times.
    ///
    /// The table is `-show_entries packet=pts,pts_time,dts,dts_time,duration,duration_time,flags:stream=time_base` in
    /// `compact=p=0` form (no section names): one `pts=0|pts_time=0.000000|...` line per packet and one `time_base=1/24000` line. FFprobe's
    /// `_time` values are text with six decimal places, so the exact times come from the integer `pts` (or `dts` when there
    /// is no `pts`) and `duration` times the time base. A line without the integers still gives the decimal values.
    ///
    /// - Parameter table: FFprobe's output.
    /// - Returns: the packets in stored order, with `exact` filled where the file gave whole numbers.
    static func parsePackets(_ table: String) -> PacketTable {
        // The result being built.
        var result = PacketTable()
        // The stream's time base as (top, bottom), set by the stream line; nil until it is read.
        var timeBase: (Int64, Int64)?
        // The whole-number (start, duration) of each kept packet in ticks, turned into nanoseconds at the end.
        var ticks: [(Int64, Int64?)?] = []
        // One packet or stream per line.
        for line in table.split(separator: "\n") {
            // Name-to-value pairs of this line, using substrings to avoid copying.
            var fields: [Substring: Substring] = [:]
            // Fields are separated by "|".
            for piece in line.split(separator: "|") {
                // Split at the first "=" only; the leading word has no "=" and is skipped below.
                let pair = piece.split(separator: "=", maxSplits: 1)
                // Keep only 'name=value' pieces.
                if pair.count == 2 { fields[pair[0]] = pair[1] }
            }
            // The stream line: "time_base=1/24000" (with `compact=p=0` FFprobe prints no section name).
            if let text = fields["time_base"] {
                // Two whole numbers around a slash.
                let numbers = text.split(separator: "/").compactMap { Int64($0) }
                // Keep the first stream's time base only.
                if numbers.count == 2, timeBase == nil { timeBase = (numbers[0], numbers[1]) }
                // A stream line is not a packet.
                continue
            }
            // The show time, or the decode time when the file has none; a packet with neither is skipped.
            guard let time = fields["pts_time"].flatMap({ Double($0) }) ?? fields["dts_time"].flatMap({ Double($0) }) else { continue }
            // Flag "D" means the packet is discarded (not shown); remember its position before appending.
            if fields["flags"]?.contains("D") ?? false { result.hidden.insert(result.stored.count) }
            // Flag "K" means keyframe; a missing duration becomes 0 and is filled in later.
            result.stored.append((time, fields["duration_time"].flatMap { Double($0) } ?? 0, fields["flags"]?.contains("K") ?? false))
            // The whole-number time: pts when present (the same choice as `pts_time ?? dts_time` above), else dts.
            let start = fields["pts"].flatMap { Int64($0) } ?? (fields["pts_time"].flatMap { Double($0) } == nil ? fields["dts"].flatMap { Int64($0) } : nil)
            // The whole-number duration, when there is one above zero.
            let length = fields["duration"].flatMap { Int64($0) }.flatMap { $0 > 0 ? $0 : nil }
            // Remember it for the conversion below.
            ticks.append(start.map { ($0, length) })
        }
        // Without a time base there are no exact times.
        guard let (num, den) = timeBase else { return result }
        // The exact start of every packet that has one.
        let starts: [Int64?] = ticks.map { $0.flatMap { nanoseconds(ticks: $0.0, num: num, den: den) } }
        // The usual spacing in nanoseconds (the middle gap between neighbouring shown times), for a packet with no duration.
        let sorted = starts.compactMap { $0 }.sorted()
        let gaps = zip(sorted.dropFirst(), sorted).map { $0 - $1 }.sorted()
        let usual = gaps.isEmpty ? 40_000_000 : gaps[gaps.count / 2]
        // Pair each start with its duration (or the usual one).
        result.exact = zip(ticks, starts).map { entry, start -> (start: Int64, duration: Int64)? in
            // No whole-number time for this packet: no exact time.
            guard let start else { return nil }
            // The duration in nanoseconds, or the usual spacing when the file gave none.
            let length = entry?.1.flatMap { nanoseconds(ticks: $0, num: num, den: den) } ?? usual
            return (start, length)
        }
        return result
    }

    /// Pictures in the order shown. Frame 1 is the first.
    // The pictures sorted by show time; index 0 is frame 1.
    let pictures: [Picture]
    /// The same pictures in stored order.
    // The same pictures in the order they sit in the file; used for the cut rules.
    private let storedOrder: [Picture]
    /// What FFmpeg counts seek positions from.
    // The container's start time; FFmpeg's seek times are counted from here.
    let fileStart: Double
    // What FFprobe said about the video and sound, set by `read` after the timeline is built.
    var video = VideoFacts()
    /// True when every picture has an exact time in whole nanoseconds (D-235), so the chapter editor can compare times exactly.
    // Worked out once when the timeline is built, so a search does not have to look at every picture again.
    private(set) var hasExactTimes = false

    // The time of the first shown picture; all times shown to the user are measured from here.
    var origin: Double { pictures.first?.time ?? 0 }
    // The number of pictures (frames) in the clip.
    var count: Int { pictures.count }
    // The clip's length in seconds: from the first picture to the end of the latest-ending one.
    var length: Double { (pictures.map { $0.time + $0.duration }.max() ?? 0) - origin }

    /// Builds the timeline from pictures in stored order.
    ///
    /// - Parameter stored: (time, duration, key) for each picture in stored order.
    /// - Parameter fileStart: the file's start time, which FFmpeg's `-ss` positions are counted from.
    /// - Parameter hidden: stored-order positions of pictures the file marks as not to be shown.
    /// - Parameter exact: for each picture in stored order, its exact (start, duration) in nanoseconds (see `parsePackets`);
    ///   empty, or of another length than `stored`, means no exact times are known.
    init(stored: [(Double, Double, Bool)], fileStart: Double, hidden: Set<Int> = [],
         exact: [(start: Int64, duration: Int64)?] = []) {
        // The exact times are used only when there is one for every picture.
        let useExact = exact.count == stored.count
        // `enumerated()` gives (offset, element) pairs, here $0 is the stored position and $1 the tuple.
        let numbered = stored.enumerated().map { index, entry -> Picture in
            // Build one `Picture` from the stored position and the (time, duration, key) tuple.
            var picture = Picture(time: entry.0, duration: entry.1, key: entry.2, hidden: hidden.contains(index), stored: index)
            // Add the exact times when the file gave them.
            if useExact, let known = exact[index] { picture.exactNs = known.start; picture.exactDurationNs = known.duration }
            return picture
        }
        // Keep the stored order as it is.
        storedOrder = numbered
        // The shown order is the same pictures sorted by their time.
        pictures = numbered.sorted { $0.time < $1.time }
        // Remember the file's start time for seeking.
        self.fileStart = fileStart
        // Exact times are usable only when there are pictures and every one has its own.
        hasExactTimes = !pictures.isEmpty && pictures.allSatisfy { $0.exactNs != nil }
    }

    /// The last frame that starts at or before an exact time, found by binary search on the whole-nanosecond times.
    ///
    /// There is no allowance either way, so "on a picture" means exactly on it, as the worker's check does (D-235).
    ///
    /// - Parameter nanoseconds: a time on the file's own clock (not counted from the first picture).
    /// - Returns: a frame number counted from 0 (0 when the time is before the first picture), or nil without exact times.
    func frame(atOrBeforeExact nanoseconds: Int64) -> Int? {
        // Only possible when every picture has an exact time.
        guard hasExactTimes else { return nil }
        // Search the range low...high, which always contains the answer.
        var low = 0, high = count - 1
        // Binary search: narrow the range until one frame is left.
        while low < high {
            // Round the middle up so `low = middle` always makes progress.
            let middle = (low + high + 1) / 2
            // The middle picture starts no later than the time: the answer is at or after it; otherwise before it.
            if (pictures[middle].exactNs ?? Int64.max) <= nanoseconds { low = middle } else { high = middle - 1 }
        }
        return low
    }

    /// The first picture at or after a frame that can be shown.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order.
    /// - Returns: the first number from `frame` on that is not hidden, or nil when none is left.
    func visible(from frame: Int) -> Int? { (frame..<count).first { !pictures[$0].hidden } }

    /// Seconds from the first picture to the start of a frame.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order; must be in range.
    func time(of frame: Int) -> Double { pictures[frame].time - origin }

    /// The last frame that starts at or before a time, found by binary search.
    ///
    /// - Parameter seconds: seconds from the first picture.
    /// - Returns: a frame number counted from 0; 0 when the time is before the second picture.
    /// A half-millisecond allowance stops rounding in typed times from picking the frame before.
    func frame(atOrBefore seconds: Double) -> Int {
        // Search the range low...high, which always contains the answer.
        var low = 0, high = count - 1
        // Binary search: narrow the range until one frame is left.
        while low < high {
            // Round the middle up so `low = middle` always makes progress.
            let middle = (low + high + 1) / 2
            // If the middle picture starts no later than the time, the answer is at or after it; otherwise before it.
            if pictures[middle].time - origin <= seconds + 0.0005 { low = middle } else { high = middle - 1 }
        }
        // The last frame that starts at or before the time.
        return low
    }

    /// The nearest keyframe after or before a frame.
    ///
    /// - Parameter frame: the frame to start from (not itself counted).
    /// - Parameter forward: true to look later in the clip, false to look earlier.
    /// - Returns: the keyframe's number, or `frame` itself when there is none in that direction.
    func keyframe(from frame: Int, forward: Bool) -> Int {
        // The frames to look at, nearest first: counting up to the end, or down to frame 0.
        let range: [Int] = forward ? Array(stride(from: frame + 1, to: count, by: 1))
            : Array(stride(from: frame - 1, through: 0, by: -1))  // or go backwards, down to frame 0
        // The first one that is a keyframe, or stay where we are.
        return range.first { pictures[$0].key } ?? frame
    }

    /// Where the kept section really begins: the last keyframe at or before the chosen start.
    ///
    /// A copy-mode cut can only begin on a keyframe, so this is where the join starts when no exact start is used.
    /// - Parameter start: the chosen start in seconds from the first picture, or nil for the beginning.
    /// - Returns: seconds from the first picture; 0 for no start.
    func cutStart(_ start: Double?) -> Double {
        // No start, or a start of zero or less, means the clip's beginning.
        guard let start, start > 0 else { return 0 }
        // Keyframes (in stored order) that are shown no later than the start, with a 1 ms allowance.
        let keys = storedOrder.filter { $0.key && $0.time <= origin + start + 0.001 }
        // The last such keyframe; fall back to the very first picture if there is none.
        return (keys.last?.time ?? origin) - origin
    }

    /// Where the kept section really ends: after the first stored picture by which the chosen end is covered
    /// and everything left out is shown later. Without reordered pictures that is exactly the chosen end.
    ///
    /// The cut keeps whole stored pictures from the starting keyframe on, so a picture stored after the
    /// cut point can still be shown before the chosen end (B-frames); those must be kept too.
    /// - Parameter end: the chosen end in seconds from the first picture, or nil for the clip's end.
    /// - Parameter start: the chosen start, which decides where counting in stored order begins.
    /// - Returns: seconds from the first picture; the clip's length when no earlier end works.
    func cutEnd(_ end: Double?, start: Double?) -> Double {
        // No end chosen: the section runs to the end of the clip.
        guard let end else { return length }
        // The real start of the section, as a keyframe time.
        let begin = cutStart(start)
        // Find where the section begins in stored order: the keyframe at that time, else the first keyframe.
        guard let first = storedOrder.firstIndex(where: { $0.key && abs($0.time - origin - begin) < 0.0005 })
            ?? storedOrder.firstIndex(where: { $0.key }) else { return length }  // no keyframe at all: keep the whole clip
        // later[i] is the earliest show time of any picture stored at position i or after; the extra slot is infinity.
        var later = [Double](repeating: .infinity, count: storedOrder.count + 1)
        // Fill it from the back, each slot taking the smaller of its own time and the one after.
        for position in storedOrder.indices.reversed() {
            // Keep the smaller of this picture's show time and the earliest one after it.
            later[position] = min(storedOrder[position].time, later[position + 1])
        }
        // The latest finish time of the pictures kept so far; starts at minus infinity.
        var covered = -Double.infinity
        // Walk forward in stored order; the last stored picture is not tried because the fallback already ends there.
        for position in first..<max(storedOrder.count - 1, first) {
            // Extend what the kept pictures cover to the end of this picture if that is later.
            covered = max(covered, storedOrder[position].time + storedOrder[position].duration)
            // Stop when the chosen end is covered and nothing stored later is shown before that point (2 ms allowance).
            if covered >= origin + end - 0.001 && later[position + 1] >= covered - 0.002 { return covered - origin }
        }
        // No earlier stopping place: keep to the end of the clip.
        return length
    }

    /// Whether a picture is stored before one that is shown earlier, or FFmpeg says the video has B-frames.
    ///
    /// B-frames are why stored order differs from shown order; they make an exact start harder.
    var reordersPictures: Bool {
        // `zip` pairs each stored picture with the next one; any pair whose second is shown earlier means reordering.
        video.hasBFrames || zip(storedOrder, storedOrder.dropFirst()).contains { $1.time < $0.time }
    }

    /// How a section starting at a time will begin: a copy of the rules in src/engine/exact_starts.py, for showing before
    /// the join. The join reads more of the file than this and has the last word.
    /// later says the section is not the first of the join.
    /// prefer is what the user asked for in Settings or for this section: "automatic", "lead-in", "recompress" or
    /// "keyframe". A method that cannot be used gives way to the next in the chain.
    ///
    /// The chain for MP4 and MOV is exact start by hidden lead-in or by re-compression (H.264 and HEVC only),
    /// else the keyframe start. For MKV only HEVC can be started exactly (by re-compression); H.264 and every
    /// other codec start at the keyframe. Each keyframe result carries the reason in its message.
    ///
    /// - Parameter start: the chosen start in seconds from the first picture, or nil.
    /// - Parameter end: the chosen end, which re-compression needs to see is past the next keyframe.
    /// - Parameter destinationExtension: "mkv", "mp4" or "mov"; decides which rules apply.
    /// - Parameter later: true when this is not the first section of the join.
    /// - Parameter prefer: the user's choice from `StartChoice.all`.
    /// - Returns: the method and, for all but `copy`, the sentence to show.
    func startMethod(start: Double?, end: Double? = nil, destinationExtension: String,
                     later: Bool = false, prefer: String = "automatic") -> StartMethod {
        // No start, a start at the beginning, or an empty clip: nothing to do but copy.
        guard let start, start > 0, !pictures.isEmpty else { return .copy }
        // The time asked for, with a 1 ms allowance for rounding.
        let at = origin + start + 0.001
        // The frame shown at that time (its position in shown order).
        let wanted = pictures.lastIndex { $0.time <= at } ?? 0
        // Already a keyframe: the cut is exact by copying.
        if pictures[wanted].key { return .copy }
        // The keyframe a plain copy would start at: the last one before, or else the first one in the clip.
        let first = pictures.lastIndex { $0.key && $0.time <= at } ?? pictures.firstIndex { $0.key } ?? 0
        // How many frames earlier than wanted that keyframe is.
        let early = wanted - first
        // Not earlier at all (odd data, or no keyframe before): copy.
        if early <= 0 { return .copy }
        // The wanted frame as the user counts it (from 1).
        let frame = wanted + 1
        // The common tail of the keyframe messages.
        let starts = "it starts \(early) frame(s) early, at keyframe \(first + 1)."
        // True when the output is MP4 or MOV, which have their own rules.
        let quickTime = ["mp4", "mov"].contains(destinationExtension.lowercased())
        // True for the two codecs the exact start rules cover.
        let known = ["h264", "hevc"].contains(video.codec)
        // B-frames (reordered pictures) make a hidden lead-in unsafe in MP4 and MOV.
        let heldBack = known && reordersPictures
        // PCM sound in a section after the first cannot be lined up around hidden pictures.
        let latePCM = later && video.pcmSound
        // Suggest MP4 or MOV in an MKV message, but only when that would really give an exact start.
        let advice = known && !heldBack && video.unlinedSound == nil && !latePCM
            ? " Choose MP4 or MOV for an exact start." : ""  // the hint; empty when it would not help
        // The opening sentence shared by every message.
        let notKeyframe = "Frame \(frame) is not a keyframe."
        // The message for a codec the exact start rules do not cover.
        let otherCodec = "\(notKeyframe) Exact starts are available for H.264 and HEVC video, so this section starts "
            + "\(early) frame(s) early, at keyframe \(first + 1)."  // how far early and which keyframe
        // The user asked for keyframe starts: honour it for every file kind.
        if prefer == "keyframe" {
            // Keyframe start, because the user asked for it.
            return .keyframe("\(notKeyframe) You asked for sections to start at a keyframe, so \(starts)")
        }
        // MP4 and MOV: try the hidden lead-in, then re-compression.
        if quickTime {
            // Other codecs cannot be started exactly here.
            guard known else { return .keyframe(otherCodec) }
            // Why a hidden lead-in cannot be used, as the message of the keyframe start it would give.
            var leadStop: String?
            // B-frames: a hidden lead-in is not confirmed to play smoothly in Apple's players.
            if heldBack {
                // Name the codec in the sentence.
                let kind = video.codec == "h264" ? "H.264" : "HEVC"
                leadStop = "\(notKeyframe) Exact starts for \(kind) video with B-frames in MP4 or MOV are not yet "  // names the codec
                    + "confirmed to play smoothly in Apple's players, so this section starts "  // reason: playback is not yet confirmed
                    + "\(early) frame(s) early, at keyframe \(first + 1)."  // and how far early the start falls
            // A sound the join cannot place around hidden pictures.
            } else if let sound = video.unlinedSound {
                // A sound the join cannot place around hidden pictures.
                leadStop = "\(notKeyframe) An exact start is not available because its \(sound) sound cannot "
                    + "be lined up around hidden pictures, so \(starts)"  // then the shared keyframe text
            // PCM sound in a section after the first.
            } else if latePCM {
                // PCM sound in a later section.
                leadStop = "\(notKeyframe) An exact start is not available because its PCM sound cannot be "
                    + "lined up around hidden pictures in a section after the first, so \(starts)"  // then the shared keyframe text
            }
            // The lead-in method exists only when nothing above stopped it.
            let lead: StartMethod? = leadStop == nil ? .leadIn(early, "\(notKeyframe) The join keeps the "
                + "\(early) frame(s) before it hidden, so this section starts exactly at frame \(frame). Nothing is "
                + "re-encoded. That was exact in tests with Apple's video reader and with FFmpeg, which players such "
                + "as IINA are built on. VLC may show a frame or two of the hidden part where the section starts.") : nil
            // The re-compression method, built below when HEVC and its limits allow.
            var recompress: StartMethod?
            // Only HEVC is re-compressed, and only when there is a keyframe later; `count` is frames to re-encode.
            if video.codec == "hevc", let count = nextKeyframe(after: wanted).map({ $0 - wanted }) {
                // True when the re-compressed run ends before the chosen end (or there is no end).
                let reaches = end.map { pictures[wanted + count].time - origin < $0 - 0.001 } ?? true
                // 10-bit pictures take twice the memory of 8-bit ones.
                let deep = video.pixelFormat.replacingOccurrences(of: "yuv420p", with: "").contains("10") ? 2 : 1
                // A rough memory estimate: 1.5 bytes a pixel for 4:2:0, times bit depth, times 1.5 for working room.
                let bytes = count * video.width * video.height * 3 / 2 * deep * 3 / 2
                // Allowed when the format suits, no sound obstacles, and (if not forced) the run is small enough.
                let possible = usable(video: video, ends: reaches) && video.unappendedSound == nil
                    && video.unlinedSound == nil && !latePCM  // no sound that blocks it
                    && (prefer == "recompress" || (count <= 250 && bytes <= 2_000_000_000))  // forced by the user, or small enough (250 pictures and about 2 GB of working memory)
                // Build the re-compression method only when all the limits above allow it.
                if possible {
                    // What the join falls back to when it cannot re-compress, for the message.
                    let alternative = lead == nil
                        ? "keyframe \(first + 1) instead and says so."  // lead-in is not available, so the join falls back to the keyframe
                        : "a hidden lead-in of \(early) frame(s) instead."  // a lead-in is available, so the join falls back to that
                    // The re-compression method with the count of pictures re-encoded and the sentence to show.
                    recompress = .recompress(count, "\(notKeyframe) The join re-compresses frames \(frame) to "
                        + "\(frame + count - 1) (\(count) frame(s)) without any loss of quality and copies the rest, so "
                        + "this section starts exactly at frame \(frame). It plays exactly in Apple's players, "
                        + "FFmpeg-based players such as IINA, and VLC. Where that cannot be done or checked, for "
                        + "example for frames that carry HDR10+ or caption data, the join uses \(alternative)")
                }
            }
            // Pick by preference: "lead-in" tries the lead-in first, anything else tries re-compression first.
            if let chosen = prefer == "lead-in" ? (lead ?? recompress) : (recompress ?? lead) { return chosen }
            // Neither exact method is possible: start at the keyframe, with the stop reason if there was one.
            return .keyframe(leadStop ?? "\(notKeyframe) \(starts)")
        }
        // MKV and WebM from here on: only HEVC can start exactly, by re-compression.
        if video.codec == "hevc" {
            // Why re-compression is not possible, or nil when it is.
            let reason: String?
            // Only 8-bit and 10-bit 4:2:0 can be re-compressed; find what this format is.
            if !["yuv420p", "yuv420p10le"].contains(video.pixelFormat) {
                // Only 8-bit and 10-bit 4:2:0 are handled; name what this one is.
                if video.pixelFormat.contains("422") || video.pixelFormat.contains("444") {
                    // Chroma subsampling 4:2:2 or 4:4:4 is not supported.
                    reason = "uses 4:2:2 or 4:4:4 colour"
                // Twelve-bit colour is not supported.
                } else if video.pixelFormat.replacingOccurrences(of: "yuv420p", with: "").contains("12") {
                    // The reason text for 12-bit.
                    reason = "is 12-bit"
                } else {
                    // Any other format: name it, or say it cannot be identified.
                    reason = "uses the picture format \(video.pixelFormat.isEmpty ? "that cannot be identified" : video.pixelFormat)"
                }
            // Interlaced video is not supported.
            } else if let order = video.fieldOrder, !["progressive", "unknown"].contains(order) {
                // Interlaced video is not re-compressed.
                reason = "is interlaced"
            // Needs a next keyframe, and the chosen end must lie beyond it.
            } else if let next = nextKeyframe(after: wanted),
                      end.map({ pictures[next].time - origin < $0 - 0.001 }) ?? true {  // no end chosen counts as beyond
                // A later keyframe exists and the chosen end is beyond it: possible.
                reason = nil
            } else {
                // No keyframe before the end, so the whole section would have to be re-encoded.
                reason = "ends before its next keyframe"
            }
            // A reason means keyframe start.
            if let reason {
                // Keyframe start with the reason and the shared tail.
                return .keyframe("Frame \(frame) is not a keyframe, and this video \(reason), so it cannot be started "
                                 + "exactly in MKV yet: \(starts)\(advice)")
            }
            // A sound MKVToolNix cannot append also stops an exact start.
            if let sound = video.unappendedSound {
                // Keyframe start because the sound cannot be appended.
                return .keyframe("\(notKeyframe) An exact start in MKV is not available because MKVToolNix cannot "
                                 + "append the \(sound) sound in this join, so \(starts)")
            }
            // Frames to re-encode: from the wanted frame up to the next keyframe (the reason check proved one exists).
            let count = (nextKeyframe(after: wanted) ?? wanted) - wanted
            // Exact start by re-compression, with the count and the sentence to show.
            return .recompress(count, "\(notKeyframe) The join re-compresses frames \(frame) to \(frame + count - 1) "
                               + "(\(count) frame(s)) without any loss of quality and copies the rest, so this "
                               + "section starts exactly at frame \(frame). Where that cannot be done or checked, for "
                               + "example for frames that carry HDR10+ or caption data, it starts at keyframe "
                               + "\(first + 1) instead, and the join says so.")
        }
        // H.264 in MKV: an exact start would need a kind of H.264 that common players decode wrongly.
        if video.codec == "h264" {
            // Keyframe start with the H.264 explanation and the shared tail.
            return .keyframe("\(notKeyframe) An exact H.264 start in MKV would need a kind of H.264 that common "
                             + "players decode wrongly, so \(starts)\(advice)")
        }
        // Any other codec in MKV.
        return .keyframe(otherCodec)
    }

    /// Whether HEVC of this kind and a run to its next keyframe can be re-compressed at all (src/engine/exact_starts.py,
    /// _reason_against_recompression).
    ///
    /// - Parameter video: the clip's facts (this shadows the property of the same name on purpose: callers may pass any).
    /// - Parameter ends: whether the re-compressed run finishes before the chosen end.
    func usable(video: VideoFacts, ends: Bool) -> Bool {
        // 8-bit or 10-bit 4:2:0 only, progressive (or unknown) fields, and the run must end before the chosen end.
        ["yuv420p", "yuv420p10le"].contains(video.pixelFormat)
            && ["progressive", "unknown"].contains(video.fieldOrder ?? "progressive") && ends  // progressive or unknown fields, and the run ends before the chosen end
    }

    /// The first keyframe after a frame, if there is one.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order.
    /// - Returns: the number of the next keyframe, or nil when no later picture is a keyframe.
    func nextKeyframe(after frame: Int) -> Int? {
        // `max(count, frame + 1)` keeps the range valid (not backwards) when frame is the last one.
        (frame + 1..<max(count, frame + 1)).first { pictures[$0].key }
    }

    /// Formats seconds as hours:minutes:seconds.milliseconds, for example 0:01:02.500.
    ///
    /// - Parameter seconds: a time; negative values are shown as zero.
    /// - Returns: text in the form accepted by the Start and End boxes.
    static func label(_ seconds: Double) -> String {
        // Round to whole milliseconds first so all fields come from one integer and cannot disagree.
        let milliseconds = Int((max(seconds, 0) * 1000).rounded())
        // %d prints an integer; %02d pads to two digits; %03d pads to three. Hours, minutes, seconds, milliseconds.
        return String(format: "%d:%02d:%02d.%03d", milliseconds / 3_600_000, milliseconds / 60_000 % 60,
                      milliseconds / 1000 % 60, milliseconds % 1000)
    }

    /// Formats whole nanoseconds as hours:minutes:seconds with nine decimal places, for example 0:00:41.708041666 (D-236).
    ///
    /// - Parameters:
    ///   - nanoseconds: a time; negative values are shown as zero.
    ///   - places: decimal places from 0 to 9 (cut, not rounded); nine by default.
    /// - Returns: text in the form accepted by the Start and End boxes.
    static func label(nanoseconds: Int64, places: Int = 9) -> String {
        // Never negative; split into whole seconds and the leftover nanoseconds.
        let value = max(nanoseconds, 0)
        let seconds = Int(value / 1_000_000_000), rest = Int(value % 1_000_000_000)
        // Hours unpadded, minutes and seconds in two digits.
        let clock = String(format: "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
        // The places kept: none to nine.
        let kept = min(max(places, 0), 9)
        if kept == 0 { return clock }
        // The nanoseconds as nine digits, cut to the places wanted.
        return clock + "." + String(String(format: "%09d", rest).prefix(kept))
    }

    /// The exact time of the first shown picture, which times in the boxes and fields are counted from. Nil when unknown.
    var originNs: Int64? { pictures.first?.exactNs }

    /// Whole nanoseconds from the first picture to the start of a frame, from the file's own integer times; nil when the
    /// file gave none (then `time(of:)` in seconds is all there is).
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order; must be in range.
    func exactTime(of frame: Int) -> Int64? {
        guard let start = pictures[frame].exactNs, let origin = originNs else { return nil }
        return start - origin
    }

    /// Whole nanoseconds from the first picture to the end of a frame (the moment the next one starts), or nil when unknown.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order; must be in range.
    func exactEnd(of frame: Int) -> Int64? {
        guard let start = exactTime(of: frame), let length = pictures[frame].exactDurationNs else { return nil }
        return start + length
    }

    /// The text a Start box takes for the start of a frame, to nine decimal places (D-236). Uses the exact time when the
    /// file gave one, otherwise the Double seconds turned into nanoseconds.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order.
    func exactLabel(of frame: Int) -> String {
        ClipTimeline.label(nanoseconds: exactTime(of: frame) ?? Int64((time(of: frame) * 1e9).rounded()))
    }

    /// The text an End box takes for the end of a frame (the moment it stops being shown), to nine decimal places.
    ///
    /// - Parameter frame: a frame number counted from 0 in shown order.
    func exactEndLabel(of frame: Int) -> String {
        // The Double fallback is the frame's start plus its length, as the box always took.
        ClipTimeline.label(nanoseconds: exactEnd(of: frame)
                           ?? Int64(((pictures[frame].time - origin + pictures[frame].duration) * 1e9).rounded()))
    }

    /// Read the clip's packet table. Nothing is decoded. Ending the group abandons the reading.
    ///
    /// Runs FFprobe three times: for the file's start time, for every video packet (time, duration and flags)
    /// and for the stream facts. FFprobe reference: https://ffmpeg.org/ffprobe.html
    ///
    /// - Parameter source: the clip file.
    /// - Parameter helpers: the group that owns the FFprobe processes, so closing the player ends them.
    /// - Returns: the timeline, with `video` filled in.
    /// - Throws: `TrimError` when FFmpeg is not installed, FFprobe fails, or the clip has no video pictures.
    static func read(_ source: URL, in helpers: HelperGroup) throws -> ClipTimeline {
        // FFprobe lives beside FFmpeg; without it nothing can be read.
        guard let ffprobe = MediaTools.find("ffprobe") else { throw TrimError("FFmpeg is not installed. Use Set Up Tools.") }
        // Ask for only the container's start time, as a bare number (csv with no key names).
        let start = try output(ffprobe, ["-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0"] + MediaTools.inputFormat(for: source) + [source.path],
                               in: helpers)
        // Ask for every packet of the first non-cover video stream ("V" excludes attached pictures), as key=value text:
        // the decimal times (six places) and the whole-number times with the stream's time base, which are exact (D-235).
        let table = try output(ffprobe, ["-v", "error", "-select_streams", "V:0", "-show_entries",
                                         "packet=pts,pts_time,dts,dts_time,duration,duration_time,flags:stream=time_base",
                                         "-of", "compact=p=0"] + MediaTools.inputFormat(for: source) + [source.path],
                               in: helpers)
        // The packets, in stored order, with their exact times.
        let packets = parsePackets(table)
        let stored = packets.stored, hidden = packets.hidden
        // A clip with no pictures cannot be shown.
        guard !stored.isEmpty else { throw TrimError("This clip has no video pictures to show.") }
        // Ask for stream facts as JSON; the colon-separated groups are stream fields, disposition and side data.
        let streams = try output(ffprobe, ["-v", "error", "-show_entries",
                                           "stream=codec_type,codec_name,pix_fmt,field_order,has_b_frames:"
                                           + "stream_disposition=attached_pic:stream_side_data=side_data_type",
                                           "-of", "json"] + MediaTools.inputFormat(for: source) + [source.path], in: helpers)
        // Some containers record no durations. The usual spacing stands in.
        // The show times, sorted, so neighbours are one picture apart.
        let times = stored.map(\.0).sorted()
        // The gaps between neighbouring times, sorted so the middle one is the typical gap (the median).
        let steps = zip(times.dropFirst(), times).map { $0 - $1 }.sorted()
        // The median gap; 0.04 s (25 pictures a second) if there is only one picture.
        let usual = steps.isEmpty ? 0.04 : steps[steps.count / 2]
        // Build the timeline, replacing any missing (zero) duration with the usual gap.
        var timeline = ClipTimeline(stored: stored.map { ($0.0, $0.1 > 0 ? $0.1 : usual, $0.2) },
                                    fileStart: Double(start.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0,
                                    hidden: hidden,
                                    // Exact times, with the usual spacing already filled in where a duration was missing.
                                    exact: packets.exact)
        // Attach the codec and sound facts.
        timeline.video = VideoFacts(streams: streams)
        // Return the finished timeline.
        return timeline
    }

    /// Runs one FFprobe command and returns what it printed.
    ///
    /// - Parameter tool: the program to run.
    /// - Parameter arguments: its command-line arguments.
    /// - Parameter helpers: the group that will own the process.
    /// - Returns: standard output as text.
    /// - Throws: `TrimError` when the tool exits with a failure status or the group refuses to start it.
    /// Process and Pipe references: https://developer.apple.com/documentation/foundation/process and
    /// https://developer.apple.com/documentation/foundation/pipe
    private static func output(_ tool: URL, _ arguments: [String], in helpers: HelperGroup) throws -> String {
        // A new process and the pipe that carries its printed output back to us.
        let process = Process(), pipe = Pipe()
        // Which program to run.
        process.executableURL = tool
        // What to pass it.
        process.arguments = arguments
        // Capture standard output in the pipe.
        process.standardOutput = pipe
        // Discard error text; FFprobe is run with `-v error` and failure is judged by the exit status.
        process.standardError = FileHandle.nullDevice
        // Start it through the group so it can be ended from outside.
        try helpers.start(process)
        // Close our copy of the writing end, otherwise the read below would never see end-of-file.
        try? pipe.fileHandleForWriting.close()
        // Read until the tool closes its output (blocks until it finishes or is killed).
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        // Wait for the exit status to be available.
        process.waitUntilExit()
        // Non-zero means FFprobe failed (or was ended by the group).
        guard process.terminationStatus == 0 else { throw TrimError("The clip could not be read.") }
        // Decode the bytes as UTF-8, replacing any invalid bytes instead of failing.
        return String(decoding: data, as: UTF8.self)
    }
}

/// An error whose only content is a sentence for the user to read.
///
/// `LocalizedError` makes `error.localizedDescription` return `errorDescription`, which the player shows.
struct TrimError: LocalizedError {
    // The sentence shown to the user.
    let errorDescription: String?
    /// Wraps a plain message so callers can write `TrimError("...")`.
    init(_ message: String) { errorDescription = message }
}

/// Runs FFmpeg to produce preview pictures as a stream of JPEG images.
///
/// FFmpeg decodes the clip from a chosen picture and writes JPEG files one after another to its standard
/// output (the "image2pipe" format); `images(from:)` cuts that byte stream back into single pictures.
/// ffmpeg reference: https://ffmpeg.org/ffmpeg.html
enum PictureDecoder {
    // For frames before this number, decoding starts at the clip's beginning and counts forward, which is exact.
    static let countedFrames = 200
    /// The widths preview pictures are decoded at, in pixels. A picture is never made wider than the file's own.
    // Three decode widths in pixels: the preview picks the smallest that fills the area.
    static let widths = [960, 1920, 2560]

    /// The width for a picture area this many pixels wide: the first step that fills it, else the widest.
    static func width(forPane pixels: Int) -> Int { widths.first { $0 >= pixels } ?? widths[widths.count - 1] }

    /// The FFmpeg command line that decodes pictures from a frame onward.
    ///
    /// - Parameter source: the clip file.
    /// - Parameter timeline: supplies each picture's time and which pictures are hidden.
    /// - Parameter frame: the first frame to produce, counted from 0 in shown order.
    /// - Parameter count: how many pictures to produce, or nil to go on to the end of the clip (playback).
    /// - Parameter width: the widest a picture may be, in pixels.
    /// - Returns: the arguments, without the program name.
    /// Filter reference: https://ffmpeg.org/ffmpeg-filters.html
    static func arguments(_ source: URL, timeline: ClipTimeline, from frame: Int, count: Int?,
                          width: Int = PictureDecoder.widths[0]) -> [String] {
        // Seek to just before the wanted picture. FFmpeg then decodes from the keyframe and starts there.
        // The wanted picture's facts.
        let picture = timeline.pictures[frame]
        // Half a picture before its time, on FFmpeg's clock, so rounding cannot land on the picture before.
        let seek = picture.time - timeline.fileStart - picture.duration / 2
        // Quiet output (errors only), and never read the keyboard, which would stop a background run.
        var arguments = ["-v", "error", "-nostdin"]
        // Near the start, seeking can land a picture early, and counting from the beginning costs little.
        let counted = frame < countedFrames
        // `-ss` before `-i` is an input seek: fast, jumps to the keyframe before the time and decodes from there.
        if !counted { arguments += ["-ss", String(format: "%.6f", seek)] }
        // Input file; `0:V:0` is the first video stream that is not a cover picture; passthrough keeps one output picture per input picture (no repeats or drops).
        arguments += MediaTools.inputFormat(for: source)
        arguments += ["-i", source.path, "-map", "0:V:0", "-fps_mode", "passthrough"]
        // Stop after this many pictures when a count is given.
        if let count { arguments += ["-frames:v", String(count)] }
        // Square pixels and a preview width keep decoding quick.
        // Counted among the pictures the decoder gives out: some files hide pictures the packet table lists.
        let skip = counted ? timeline.pictures[..<frame].filter { !$0.hidden }.count : 0
        // The select filter drops the first `skip` decoded pictures (n counts from 0); no filter when nothing is skipped.
        let select = skip > 0 ? "select='gte(n,\(skip))'," : ""
        // Filters: make non-square pixels square (sar is the sample aspect ratio), then shrink to at most `width` wide with an even height (-2).
        // Wide pixels (sar above 1) widen the picture; tall pixels (sar below 1, for example NTSC DVD at 8:9) make it taller. Both sizes stay even.
        // Then encode each picture as JPEG (quality 4, lower is better) and write them back to back to standard output.
        arguments += ["-vf", select + "scale='trunc(iw*max(sar,1)/2)*2':'trunc(ih/min(sar,1)/2)*2',scale='min(\(width),iw)':-2", "-c:v", "mjpeg", "-q:v", "4",
                      "-f", "image2pipe", "pipe:1"]
        // Return the finished list.
        return arguments
    }

    /// Split complete JPEG images off the front of a buffer.
    ///
    /// A JPEG file ends with the two bytes FF D9 (the end-of-image marker). Inside the picture data a 0xFF byte
    /// is always followed by 0x00, so FF D9 cannot appear earlier by accident.
    ///
    /// - Parameter buffer: bytes read so far; complete images are removed from its front and any partial one stays.
    /// - Returns: the complete images, in order.
    static func images(from buffer: inout Data) -> [Data] {
        // The images found so far.
        var found: [Data] = []
        // The end-of-image marker bytes.
        let end = Data([0xFF, 0xD9])
        // Repeat while the buffer still holds a marker.
        while let range = buffer.range(of: end) {
            // Copy everything up to and including the marker as one image.
            found.append(buffer.subdata(in: buffer.startIndex..<range.upperBound))
            // Remove that image from the buffer.
            buffer.removeSubrange(buffer.startIndex..<range.upperBound)
        }
        // Return every whole picture found.
        return found
    }

    /// Decodes a run of pictures and waits until FFmpeg has finished.
    ///
    /// - Parameter source: the clip file.
    /// - Parameter timeline: the clip's timeline.
    /// - Parameter frame: the first frame wanted (counted from 0, shown order).
    /// - Parameter count: how many pictures to decode.
    /// - Parameter width: the widest a picture may be, in pixels.
    /// - Parameter helpers: the group that owns the FFmpeg process, so it can be ended from outside.
    /// - Returns: the JPEG data of each picture decoded, or an empty list when FFmpeg is missing, could not
    ///   start, or was ended. Errors are not reported; an empty result is what the caller shows as "could not be shown".
    static func decode(_ source: URL, timeline: ClipTimeline, from frame: Int, count: Int, width: Int,
                       in helpers: HelperGroup) -> [Data] {
        // Without FFmpeg there is nothing to show.
        guard let ffmpeg = MediaTools.find("ffmpeg") else { return [] }
        // A process and the pipe for its standard output.
        let process = Process(), pipe = Pipe()
        // Which program, with which arguments.
        process.executableURL = ffmpeg
        // Build the full FFmpeg command line for this run.
        process.arguments = arguments(source, timeline: timeline, from: frame, count: count, width: width)
        // Capture the pictures; discard error text.
        process.standardOutput = pipe
        // Discard error text; an empty result already tells the caller it failed.
        process.standardError = FileHandle.nullDevice
        // Start through the group; a refusal (group ended) or launch failure gives no pictures.
        guard (try? helpers.start(process)) != nil else { return [] }
        // Close our copy of the writing end so reading can reach end-of-file.
        try? pipe.fileHandleForWriting.close()
        // Read everything FFmpeg writes (blocks until it finishes or is killed).
        var data = pipe.fileHandleForReading.readDataToEndOfFile()
        // Collect its exit.
        process.waitUntilExit()
        // Cut the byte stream into single JPEG images.
        return images(from: &data)
    }
}

/// The still pictures kept ready, limited by their size in memory: a wide picture is several times a narrow one, so a
/// number of pictures would not say how much they hold.
enum PictureCache {
    // The most memory the kept pictures may use: 160 MiB.
    static let budget = 160 * 1024 * 1024
    /// Pictures this near the one shown are kept whatever the budget, or stepping would decode them again and again.
    // How many frames either side of the shown one are always kept.
    static let always = 8

    /// The cache brought inside the budget, dropping the pictures furthest from the one shown first.
    ///
    /// - Parameter cache: picture data keyed by frame number.
    /// - Parameter shown: the frame on screen, which the distance is measured from.
    /// - Parameter budget: the most bytes to keep (a parameter so tests can use a small one).
    /// - Returns: the cache, unchanged when it fits.
    static func trimmed(_ cache: [Int: Data], around shown: Int, budget: Int = PictureCache.budget) -> [Int: Data] {
        // Total bytes held now, found by adding up every picture's size.
        var total = cache.values.reduce(0) { $0 + $1.count }
        // Nothing to do while it fits.
        guard total > budget else { return cache }
        // Work on a copy (Swift dictionaries are values, so the argument is untouched).
        var kept = cache
        // Frame numbers from furthest to nearest; ties go to the higher frame number.
        for number in cache.keys.sorted(by: { (abs($0 - shown), $0) > (abs($1 - shown), $1) }) {
            // Stop once it fits, or when only the always-kept nearby pictures are left (all later ones are nearer).
            if total <= budget || abs(number - shown) <= always { break }
            // Remove this picture and take its size off the total.
            total -= kept.removeValue(forKey: number)?.count ?? 0
        }
        // Return the trimmed copy.
        return kept
    }
}

/// Plays a clip: pictures and the first audio track, both decoded by FFmpeg from the same position.
///
/// Two FFmpeg processes run: one writes pictures, one writes raw sound. A reader thread for each pulls the
/// bytes in; pictures wait in a list for `TrimModel.tick` to take them at the right time, and sound is handed
/// to an `AVAudioPlayerNode`, which plays it. `stop()` ends everything. Marked `@unchecked Sendable` because
/// the shared state is guarded by locks the compiler cannot see.
/// AVFoundation reference: https://developer.apple.com/documentation/avfoundation
private final class Playback: @unchecked Sendable {
    // The FFmpeg processes of this playback.
    private let helpers = HelperGroup()
    // The sound engine and the node that plays the buffers we give it.
    private let engine = AVAudioEngine()
    // The node that plays the buffers we schedule.
    private let node = AVAudioPlayerNode()
    // The sound format FFmpeg is asked for: 48 000 samples a second, two channels, 32-bit floating point.
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    // Guards `pictures`, `ended` and `stopped`.
    private let lock = NSLock()
    /// Keeps sound from being started while, or after, the engine is stopped.
    // Taken while scheduling or stopping sound, so the two never overlap.
    private let soundLock = NSLock()
    // Decoded pictures waiting to be shown.
    private var pictures: [Data] = []
    // Set when the picture reader has seen the end of FFmpeg's output.
    private var ended = false
    // Set by `stop()` so the reader threads leave their loops.
    private var stopped = false

    /// Connect the player node to the engine's output mixer, using the same format as the sound we feed it.
    init() {
        // Add the player node to the engine.
        engine.attach(node)
        // Route the node's sound to the output mixer, using our format.
        engine.connect(node, to: engine.mainMixerNode, format: format)
    }

    /// Starts FFmpeg with the given arguments and gives back the end of its output pipe to read.
    ///
    /// - Parameter arguments: FFmpeg's arguments.
    /// - Returns: the read end of the pipe, or nil when FFmpeg is missing or the group refused to start it.
    private func launch(_ arguments: [String]) -> FileHandle? {
        // No FFmpeg, no playback.
        guard let ffmpeg = MediaTools.find("ffmpeg") else { return nil }
        // A process and its output pipe.
        let process = Process(), pipe = Pipe()
        // The FFmpeg program to run.
        process.executableURL = ffmpeg
        // The command line to give it.
        process.arguments = arguments
        // Pictures or sound come back through the pipe; error text is discarded.
        process.standardOutput = pipe
        // Discard error text.
        process.standardError = FileHandle.nullDevice
        // Start through the group (nil if ended or the app is quitting).
        guard (try? helpers.start(process)) != nil else { return nil }
        // Close our copy of the writing end so the reader sees end-of-file when FFmpeg exits.
        try? pipe.fileHandleForWriting.close()
        // Hand back the end of the pipe to read from.
        return pipe.fileHandleForReading
    }

    // Reads `stopped` under the lock, because other threads write it.
    private var isStopped: Bool { lock.lock(); defer { lock.unlock() }; return stopped }

    /// Starts the picture and sound readers.
    ///
    /// - Parameter source: the clip.
    /// - Parameter timeline: the clip's timeline (for the start time).
    /// - Parameter frame: the frame to start from.
    /// - Parameter muted: when true no sound is decoded or played.
    /// - Parameter width: the picture width to decode at.
    func start(_ source: URL, timeline: ClipTimeline, from frame: Int, muted: Bool, width: Int) {
        // Start FFmpeg for the pictures, with no count so it runs to the end of the clip.
        if let video = launch(PictureDecoder.arguments(source, timeline: timeline, from: frame, count: nil, width: width)) {
            // A plain thread, because reading blocks and must not occupy Swift's task pool.
            Thread.detachNewThread { [weak self] in
                // Bytes read but not yet cut into whole pictures.
                var buffer = Data()
                // `while let self` unwraps the weak reference each turn, ending the loop if the Playback is gone.
                while let self, !self.isStopped {
                    // Reading pauses while enough pictures wait, which pauses FFmpeg too.
                    // Count the waiting pictures under the lock.
                    self.lock.lock(); let waiting = self.pictures.count; self.lock.unlock()
                    // Over 48 waiting: sleep 20 ms and look again; the full pipe makes FFmpeg wait as well.
                    if waiting > 48 { Thread.sleep(forTimeInterval: 0.02); continue }
                    // Read what is available (blocks until some bytes arrive or the pipe closes).
                    let block = video.availableData
                    // Empty data means end-of-file: FFmpeg finished or was killed.
                    if block.isEmpty { break }
                    // Add to the unfinished bytes.
                    buffer.append(block)
                    // Cut off every whole picture now in the buffer.
                    let found = PictureDecoder.images(from: &buffer)
                    // Publish them to the waiting list under the lock.
                    self.lock.lock(); self.pictures += found; self.lock.unlock()
                }
                // Tell `take` that no more pictures are coming.
                self?.lock.lock(); self?.ended = true; self?.lock.unlock()
            }
        }
        // The sound's start time on the file's own clock.
        let seek = timeline.pictures[frame].time - timeline.fileStart
        // FFmpeg arguments: seek, read the clip, first audio stream (the `?` makes it optional), no video,
        // two channels, 48 kHz, written as raw little-endian 32-bit floats to standard output.
        let sound = ["-v", "error", "-nostdin", "-ss", String(format: "%.6f", max(seek, 0))] + MediaTools.inputFormat(for: source) + ["-i", source.path,
                     "-map", "0:a:0?", "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "pipe:1"]
        // The engine starts first, so no sound is decoded when it cannot be played.
        // Continue only when not muted, the engine started, and FFmpeg for the sound could be started; else play silently.
        guard !muted, (try? engine.start()) != nil, let audio = launch(sound) else { return }
        // Eight buffers may wait. Counting up from none allows release while some are still held.
        // A semaphore counts free buffer slots; `signal` adds one.
        let slots = DispatchSemaphore(value: 0)
        // Give it eight free slots to begin with.
        for _ in 0..<8 { slots.signal() }
        // A second reader thread, for sound.
        Thread.detachNewThread { [weak self] in
            // Raw bytes read but not yet turned into buffers.
            var buffer = Data()
            // One buffer is 4800 frames (0.1 s); a frame is two 4-byte floats, so 4800 * 8 bytes.
            let chunk = 4800 * 8
            // Loop until stopped, unwrapping the weak reference each time.
            while let self, !self.isStopped {
                // Read what is available; blocks until bytes arrive or the pipe closes.
                let block = audio.availableData
                // End-of-file: stop reading.
                if block.isEmpty { break }
                // Add to the pending bytes.
                buffer.append(block)
                // Make buffers while a whole chunk is available.
                while buffer.count >= chunk && !self.isStopped {
                    // A buffer able to hold 4800 frames; give up the whole thread if memory is refused.
                    guard let sound = AVAudioPCMBuffer(pcmFormat: self.format, frameCapacity: 4800) else { return }
                    // Say how many frames are filled in.
                    sound.frameLength = 4800
                    // Look at the chunk's bytes as memory.
                    buffer.prefix(chunk).withUnsafeBytes { bytes in
                        // View the bytes as 32-bit floats.
                        let values = bytes.bindMemory(to: Float.self)
                        // FFmpeg interleaves channels (left, right, left, ...); split them into the buffer's two channel arrays.
                        for n in 0..<4800 {
                            // Left channel gets the even-numbered floats.
                            sound.floatChannelData![0][n] = values[2 * n]
                            // Right channel gets the odd-numbered floats.
                            sound.floatChannelData![1][n] = values[2 * n + 1]
                        }
                    }
                    // Drop the used bytes.
                    buffer.removeFirst(chunk)
                    // Wait for a free slot, checking every 0.1 s whether playback was stopped meanwhile.
                    while slots.wait(timeout: .now() + 0.1) == .timedOut { if self.isStopped { return } }
                    // Hold the sound lock so `stop()` cannot stop the engine in the middle of scheduling.
                    self.soundLock.lock()
                    // Check again under the lock, because stop() may have run while waiting.
                    if !self.isStopped {
                        // Queue the buffer; when it has been played the slot is given back.
                        self.node.scheduleBuffer(sound) { slots.signal() }
                        // Start the node on the first buffer, provided the engine is running.
                        if !self.node.isPlaying && self.engine.isRunning { self.node.play() }
                    }
                    // Release the sound lock.
                    self.soundLock.unlock()
                }
            }
        }
    }

    /// The next waiting picture, and whether the video has finished.
    ///
    /// When the screen is behind, several pictures are waiting; only the newest of the requested ones is returned
    /// and the older ones are dropped, so the display catches up.
    ///
    /// - Parameter count: how many pictures are due.
    /// - Returns: the picture data to show (nil if none waits), how many pictures were used up, and true only
    ///   when none was available and the reader has reached the end of the video.
    func take(_ count: Int) -> (Data?, Int, Bool) {
        // Lock for the whole function; `defer` releases it on return.
        lock.lock(); defer { lock.unlock() }
        // Never take more than are waiting.
        let number = min(count, pictures.count)
        // None waiting: nothing to show; report whether the video has ended.
        guard number > 0 else { return (nil, 0, ended) }
        // The newest of the pictures being taken is the one to show.
        let last = pictures[number - 1]
        // Remove the taken pictures from the front of the list.
        pictures.removeFirst(number)
        // Return the picture, how many were used, and not finished.
        return (last, number, false)
    }

    // True while at least one picture waits; `TrimModel.tick` waits for this before starting its clock.
    var hasPictures: Bool { lock.lock(); defer { lock.unlock() }; return !pictures.isEmpty }

    /// Stops everything: readers, FFmpeg and the sound.
    ///
    /// Side effects: ends both FFmpeg processes, empties the picture list and stops the sound engine.
    func stop() {
        // Tell the reader threads to leave, and throw away waiting pictures.
        lock.lock(); stopped = true; pictures = []; lock.unlock()
        // Kill FFmpeg; this also ends the reads blocked on its pipes.
        helpers.end()
        // Keep the sound threads from scheduling a buffer while the engine is stopped.
        soundLock.lock(); defer { soundLock.unlock() }
        // Stop the player node, then the engine.
        node.stop()
        // Stop the engine itself.
        engine.stop()
    }
}

/// The state of the trim player for one clip.
///
/// It owns the clip's timeline, the picture on screen, the cache of decoded pictures and playback. It runs on
/// the main actor (the UI thread), and `@Published` properties make SwiftUI redraw when they change; the
/// decoding work is done on background tasks and its results come back here.
/// References: https://developer.apple.com/documentation/combine/observableobject and
/// https://docs.swift.org/swift-book/documentation/the-swift-programming-language/concurrency/
@MainActor
final class TrimModel: ObservableObject {
    // The clip's pictures and facts; nil until reading finishes.
    @Published private(set) var timeline: ClipTimeline?
    // The picture on screen; nil before the first one is ready.
    @Published private(set) var picture: NSImage?
    // The frame number on screen, counted from 0.
    @Published private(set) var frame = 0
    // True while the clip is playing.
    @Published private(set) var playing = false
    // A sentence shown over the picture when something went wrong; empty when all is well.
    @Published private(set) var problem = ""
    // The Mute checkbox; it takes effect the next time Play is pressed.
    @Published var muted = false
    // Raised each time a clip's timeline has been read and published, so the view can start a preview that was waiting for a clip to load (D-541).
    @Published private(set) var loadedCount = 0
    // Raised each time a range played by `playRange` ends by itself (it reached its last frame or the end of the video), so the view can play the next one.
    @Published private(set) var rangeEnds = 0
    // True when the last stop was a range ending by itself (not the person pausing, or a new clip loading); read when `playing` turns false.
    private(set) var stoppedAtRangeEnd = false
    // The last frame of the range being played, or nil when playing without a limit.
    private var playUntil: Int?

    // The loaded clip.
    private(set) var source: URL?
    /// The tools reading the loaded clip and decoding its still pictures.
    // The group owning the tools for the loaded clip; replaced on each load.
    private var helpers = HelperGroup()
    // Decoded JPEG data by frame number.
    private var cache: [Int: Data] = [:]
    /// The width pictures are decoded at now, one of `PictureDecoder.widths`, to suit the picture area.
    // Starts at the smallest width.
    private(set) var decodeWidth = PictureDecoder.widths[0]
    // A waiting task that will change the decode width once the window stops being resized.
    private var widthWait: Task<Void, Never>?
    // The frame the user last asked to see.
    private var wanted = 0
    // True while a batch of pictures is being decoded, so only one batch runs at a time.
    private var decoding = false
    // The running playback, if any.
    private var playback: Playback?
    // The 60-times-a-second timer that advances playback.
    private var clock: Timer?
    // The frame playback began at.
    private var playStart = 0
    // When the first picture arrived; the playback clock counts from here (nil until then).
    private var playTime: Date?
    // How many pictures playback has shown so far.
    private var shown = 0
    // Raised on each load and close, so work started for an older clip can tell it is out of date.
    private var generation = 0

    /// Loads a clip: ends the work for the old one, reads the new one's packet table and shows its first picture.
    ///
    /// Failures are put in `problem` rather than thrown.
    /// - Parameter clip: the file to load.
    func load(_ clip: URL) {
        // Stop any playing and end the old clip's tools.
        stop()
        // End the old group's tools.
        helpers.end()
        // A fresh group for the new clip; keep a local reference for the background task below.
        helpers = HelperGroup()
        // Keep this group for the background task, since `helpers` may be replaced again.
        let reading = helpers
        // Make older results recognisable as out of date.
        generation += 1
        // This load's number, compared later with `generation`.
        let current = generation
        // Reset everything shown to the new, empty state.
        source = clip
        // Forget the old timeline.
        timeline = nil
        // Forget the old picture.
        picture = nil
        // Clear any old message.
        problem = ""
        // Back to the first frame.
        frame = 0
        // Empty the picture cache.
        cache = [:]
        // An asynchronous task that stays on the main actor except where told otherwise.
        Task {
            do {
                // Do the slow reading off the main thread and wait for the result.
                let read = try await Task.detached(priority: .userInitiated) { try ClipTimeline.read(clip, in: reading) }.value
                // A newer load or a close has happened meanwhile: drop this result.
                guard current == generation else { return }
                // Publish the timeline and show the first frame.
                timeline = read
                // Tell the view a clip is ready (a waiting preview can start).
                loadedCount += 1
                // Show the first frame.
                show(0)
            // Reading failed.
            } catch {
                // Same staleness check, then show the error text.
                guard current == generation else { return }
                // Show the error's message to the user.
                problem = error.localizedDescription
            }
        }
    }

    /// Move to a frame, stopping playback.
    ///
    /// - Parameter target: the frame number; it is limited to the clip, so a huge value means the last frame.
    func show(_ target: Int) {
        // Nothing to show before the clip has been read.
        guard let timeline else { return }
        // Showing a particular frame ends playing.
        if playing { stop() }
        // Keep the frame in range (0 to last).
        frame = min(max(target, 0), timeline.count - 1)
        // Remember it as the frame the decoder should aim at.
        wanted = frame
        // If this picture is cached, show it at once.
        if let data = cache[frame] { picture = NSImage(data: data) }
        // Keep pictures ready on both sides, so stepping either way is immediate.
        // True when any frame within 6 of this one is not cached.
        let missing = (max(frame - 6, 0)...min(frame + 6, timeline.count - 1)).contains { cache[$0] == nil }
        // Decode a batch around it if so.
        if missing { decodeAround() }
    }

    /// Moves by a number of frames (negative to go back).
    func step(_ amount: Int) { show(frame + amount) }

    /// Moves by about a number of seconds (negative to go back), landing on the frame that starts at or before that time.
    func jump(seconds: Double) {
        // Needs a timeline.
        guard let timeline else { return }
        // Convert the time to a frame and show it.
        show(timeline.frame(atOrBefore: timeline.time(of: frame) + seconds))
    }

    /// Moves to the next or previous keyframe, staying put when there is none.
    func keyframe(forward: Bool) {
        // Needs a timeline.
        guard let timeline else { return }
        // Find the keyframe in that direction and show it.
        show(timeline.keyframe(from: frame, forward: forward))
    }

    /// The picture area is this many pixels wide. When that calls for another width, the pictures are decoded again
    /// once the size has stopped changing and no mouse button is held: never in the middle of a drag or a resize.
    ///
    /// - Parameter pixelWidth: the area's width in screen pixels; zero or less is ignored.
    func picturePane(pixelWidth: Int) {
        // An unmeasured area (width zero) says nothing.
        guard pixelWidth > 0 else { return }
        // The decode width that would fill this area.
        let step = PictureDecoder.width(forPane: pixelWidth)
        // A newer size replaces any change that was waiting.
        widthWait?.cancel()
        // Forget the cancelled task.
        widthWait = nil
        // Already decoding at this width: nothing to do.
        guard step != decodeWidth else { return }
        // Nothing cached and nothing being decoded: switch at once, since no work is thrown away.
        if cache.isEmpty && !decoding { decodeWidth = step; return }
        // Otherwise wait, from a task that holds this model only weakly.
        widthWait = Task { [weak self] in
            // Repeat the wait while a mouse button is down (a drag in progress).
            repeat {
                // Sleep 350 ms; the sleep throws if the task is cancelled, which `try?` ignores.
                try? await Task.sleep(nanoseconds: 350_000_000)
                // A newer size cancelled this task: leave without changing anything.
                if Task.isCancelled { return }
            // Loop again while any mouse button is down.
            } while NSEvent.pressedMouseButtons != 0
            // The size has settled: switch width.
            self?.use(width: step)
        }
    }

    /// Switches to a new decode width and decodes again.
    ///
    /// - Parameter width: one of `PictureDecoder.widths`.
    private func use(width: Int) {
        // No change.
        guard width != decodeWidth else { return }
        // Use the new width from now on.
        decodeWidth = width
        // The picture on screen stays until the new one is ready.
        // Cached pictures have the old width, so throw them away.
        cache = [:]
        // While playing, the running playback keeps its own width; otherwise decode a batch at the new width.
        if !playing { decodeAround() }
    }

    /// Decodes a batch of pictures around the wanted frame in the background and fills the cache.
    ///
    /// Only one batch runs at a time. If the user moved or the clip or width changed while it ran, it starts
    /// another batch for the new place.
    private func decodeAround() {
        // Only one batch at once, and only with a clip loaded.
        guard !decoding, let timeline, let source else { return }
        // Mark a batch as running.
        decoding = true
        // Copy the values the background work needs, so it does not read changing state.
        let target = wanted, current = generation, decoder = helpers, width = decodeWidth
        // Pictures the file hides cannot be decoded, so start at the first that can.
        // Start 24 frames before the target (not below 0) so stepping back is covered.
        let first = timeline.visible(from: max(target - 24, 0)) ?? max(target - 24, 0)
        // Decode up to 56 pictures, fewer near the end of the clip.
        let number = min(timeline.count - first, 56)
        // Start the background job on the main actor.
        Task {
            // Decode on a background thread and wait for the list of JPEG data.
            let images = await Task.detached(priority: .userInitiated) {
                // Decode in the background; the arguments were copied above.
                PictureDecoder.decode(source, timeline: timeline, from: first, count: number, width: width, in: decoder)
            }.value  // wait for the decoded list
            // Out of date (another clip loaded, or the width changed).
            guard current == generation, width == decodeWidth else {
                // Release the guard so a new batch can run.
                decoding = false
                // A newer clip, or another picture width, may have been waiting for this older work to finish.
                if cache[wanted] == nil { decodeAround() }
                // Leave without storing out-of-date pictures.
                return
            }
            // Store each picture under its frame number.
            for (offset, data) in images.enumerated() { cache[first + offset] = data }
            // Keep the cache inside its memory budget.
            cache = PictureCache.trimmed(cache, around: wanted)
            // Another batch may now start.
            decoding = false
            // Show the wanted picture if it is now cached.
            if let data = cache[wanted] { picture = NSImage(data: data) }
            // The wanted frame is one the file hides: show a message instead and, if the user moved on, decode for the new place.
            if timeline.pictures[wanted].hidden {
                // Clear the picture, since nothing can be shown.
                picture = nil
                // Tell the user.
                problem = "This file hides this picture. It plays from a later one."
                // The user moved on, so decode where they are now.
                if wanted != target { decodeAround() }
                // Nothing more to do for this batch.
                return
            }
            // No pictures at all means the decoder failed; otherwise clear any earlier message.
            if images.isEmpty { problem = "This part of the clip could not be shown." } else { problem = "" }
            // The user moved while this batch ran and the new place is not cached: decode again.
            if wanted != target && cache[wanted] == nil { decodeAround() }
        }
    }

    /// Plays from one frame to another and stops there (Play Kept Part, and each half of Play the Join, D-541).
    /// - Parameters:
    ///   - first: the frame to start from, counted from 0.
    ///   - last: the last frame to show, counted from 0; playing stops when the counter reaches it, or at the end of the video.
    func playRange(from first: Int, to last: Int) {
        // Needs a loaded clip.
        guard let timeline else { return }
        stop()
        let start = min(max(first, 0), timeline.count - 1)
        // A range of a single picture, or one at the very last picture, has nothing to play: show it and say it ended.
        if last <= start || start >= timeline.count - 1 {
            show(start)
            stoppedAtRangeEnd = true
            rangeEnds += 1
            return
        }
        frame = start
        playUntil = min(last, timeline.count - 1)
        stoppedAtRangeEnd = false
        play()
    }

    /// Plays when paused; when playing, pauses on the frame the counter shows.
    func togglePlay() {
        // `guard ... else { return play() }` starts playing when not playing (play() returns Void, so this is allowed).
        guard playing else { return play() }
        // Playing: stop the playback machinery.
        stop()
        // Show exactly the frame the counter names.
        show(frame)
    }

    /// Starts playback from the current frame, going back to the first frame when at the last one.
    private func play() {
        // Needs a loaded clip.
        guard let timeline, let source else { return }
        // At the end, start again from the beginning.
        if frame >= timeline.count - 1 { frame = 0 }
        // Not (yet) the end of a range: a pause by the person after this is just a pause.
        stoppedAtRangeEnd = false
        // A new playback (its own FFmpeg group and sound engine).
        let player = Playback()
        // Keep the playback so tick() and stop() can reach it.
        playback = player
        // Reset the counters used by `tick`.
        playing = true
        // Remember the frame playback began at.
        playStart = frame
        // No pictures shown yet.
        shown = 0
        // The clock starts when the first picture arrives.
        playTime = nil
        // Start decoding pictures and sound from this frame.
        player.start(source, timeline: timeline, from: frame, muted: muted, width: decodeWidth)
        // Call `tick` 60 times a second; the closure holds this model weakly and hops to the main actor.
        clock = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
            // Run tick() on the main actor.
            Task { @MainActor in self?.tick() }
        }
    }

    /// One step of the playback clock: shows the picture that is due now.
    ///
    /// The clock starts only when the first picture has arrived, so slow decoding at the start does not make
    /// the first frames count as late.
    private func tick() {
        // Only while playing, with a clip and a playback.
        guard playing, let timeline, let playback else { return }
        // Not started yet: wait for the first picture, then start the clock.
        if playTime == nil {
            // No picture has arrived yet, so wait for the next tick.
            guard playback.hasPictures else { return }
            // Start the clock now, as the first picture is ready.
            playTime = Date()
        }
        // Seconds since the clock started.
        let elapsed = Date().timeIntervalSince(playTime!)
        // How many pictures should have been shown by now (frame at the elapsed time, counted from the start frame).
        let due = timeline.frame(atOrBefore: timeline.time(of: playStart) + elapsed) - playStart + 1
        // Nothing new is due.
        guard due > shown else { return }
        // The counter follows the pictures actually taken, so it never runs ahead of what is on screen.
        // Take the newest due picture; `finished` is true only at the end of the video.
        let (data, taken, finished) = playback.take(due - shown)
        // A picture was available.
        if let data {
            // Count the pictures used up and move the frame counter to match.
            shown += taken
            // The counter shows the last picture taken, never past the last frame.
            frame = min(playStart + shown - 1, timeline.count - 1)
            // Show the picture.
            picture = NSImage(data: data)
        }
        // A range being played ends at its last frame, or at the end of the video: stop, settle on that frame and tell the view.
        if let until = playUntil, frame >= until || finished || frame >= timeline.count - 1 {
            stoppedAtRangeEnd = true
            stop()
            show(frame)
            rangeEnds += 1
            return
        }
        // At the end of the video or the last frame: stop and settle on the final frame.
        if finished || frame >= timeline.count - 1 {
            // Stop the playback machinery.
            stop()
            // Settle on the final frame as a still picture.
            show(frame)
        }
    }

    /// Stops playback: the timer, the FFmpeg tools and the sound.
    func stop() {
        // Stop the timer and forget it.
        clock?.invalidate()
        // Forget the timer.
        clock = nil
        // Stop the playback and forget it.
        playback?.stop()
        // Forget the playback.
        playback = nil
        // A limited range is over (or was abandoned).
        playUntil = nil
        // Mark as not playing.
        playing = false
    }

    /// Closes the player: stops everything and forgets the clip.
    ///
    /// Raising `generation` makes any decoding still running discard its result.
    func close() {
        // Stop playing first.
        stop()
        // Cancel a waiting width change.
        widthWait?.cancel()
        // End the reading and decoding tools.
        helpers.end()
        // Make any decoding still running discard its result.
        generation += 1
        // Forget the clip and its pictures.
        source = nil
        // Forget the timeline.
        timeline = nil
        // Empty the picture cache.
        cache = [:]
    }
}

/// The size of the black area a player draws its picture in, in points.
///
/// A SwiftUI "preference" is a value a child view reports upward to its ancestors. This one carries the picture
/// area's size from `reportsPicturePane()` up to `feedsPictureWidth(to:)`.
/// Reference: https://developer.apple.com/documentation/swiftui/view
struct PicturePaneKey: PreferenceKey {
    // The value used until a view reports one.
    static let defaultValue = CGSize.zero

    /// Combines reports from several views (only one is expected): the latest real size wins.
    static func reduce(value: inout CGSize, nextValue: () -> CGSize) {
        // Read the next report.
        let next = nextValue()
        // Ignore an empty size, which is a view that has not been laid out yet.
        if next != .zero { value = next }
    }
}

/// Adds `reportsPicturePane()` to every view.
extension View {
    /// Tells the views above how big this picture area is.
    func reportsPicturePane() -> some View {
        // A GeometryReader in the background learns this view's size without changing its layout; the clear
        // colour is drawn only so the reader has something to attach the preference to.
        background(GeometryReader { box in Color.clear.preference(key: PicturePaneKey.self, value: box.size) })
    }
}

/// Passes the width of the picture area, in screen pixels, to the player that decodes the pictures.
///
/// The area is measured in points; multiplying by the display scale (2 on a Retina screen) gives the pixels,
/// so the decoder can pick a width that is sharp without being larger than needed.
private struct PictureWidthFeed: ViewModifier {
    // The model to tell.
    let model: TrimModel
    // Pixels per point of the screen this view is on; SwiftUI updates it when the window moves to another screen.
    @Environment(\.displayScale) private var scale
    // The last reported width in points, kept so a change of screen scale can be reported again.
    @State private var points: CGFloat = 0

    /// Converts a width in points to pixels and gives it to the model.
    ///
    /// - Parameter width: the area's width in points.
    /// - Parameter scale: pixels per point.
    private func send(_ width: CGFloat, _ scale: CGFloat) {
        // Round to whole pixels.
        let pixels = Int((width * scale).rounded())
        // The model is on the main actor, so hop to it; done as a task so it never changes state mid-redraw.
        Task { @MainActor in model.picturePane(pixelWidth: pixels) }
    }

    /// Wraps the content, listening for size reports and for changes of screen scale.
    func body(content: Content) -> some View {
        // Start from the wrapped content and add the modifiers below.
        content
            // Called whenever the picture area's size changes.
            .onPreferenceChange(PicturePaneKey.self) { size in
                // Only the width matters.
                let width = size.width
                // Update the saved width and tell the model, on the main actor and outside the view update.
                Task { @MainActor in
                    // Remember the width in points.
                    points = width
                    // Report it to the model in pixels.
                    send(width, scale)
                }
            }
            // A new screen scale (moved to another display) gives a new pixel width for the same points.
            .onChange(of: scale) { send(points, $0) }
    }
}

/// Adds `feedsPictureWidth(to:)` to every view.
extension View {
    /// Keeps `model` told how wide the picture area inside this view is.
    func feedsPictureWidth(to model: TrimModel) -> some View { modifier(PictureWidthFeed(model: model)) }
}

/// A line of changing text that keeps the width of its widest form, so that the row it is in does not rearrange itself
/// while the person steps through a file.
struct SteadyText: View {
    // The text to show now.
    let shown: String
    // The longest text it will ever show; its width is reserved.
    let widest: String

    /// The visible text laid over an invisible copy of the widest text.
    var body: some View {
        // Stack the two texts on top of each other, aligned at the left.
        ZStack(alignment: .leading) {
            // Invisible, so it only takes up room; hidden from VoiceOver so the text is not read twice.
            Text(widest).hidden().accessibilityHidden(true)
            // The visible text, which may be shorter.
            Text(shown)
        }
        // Digits all the same width, so changing numbers do not make the text jitter.
        .monospacedDigit()
        // Use the content's own size instead of stretching.
        .fixedSize()
    }
}

/// The window the player is shown in.
///
/// A small reference box (a class, so it can be shared and filled in later) that `WindowReader` fills in and the
/// key handler reads. The reference is weak so the box does not keep the window alive.
final class HostWindow { weak var window: NSWindow? }

/// An invisible AppKit view that finds out which window it sits in and records it in a `HostWindow`.
///
/// SwiftUI has no direct way to ask for its window; this is the usual workaround.
/// Reference: https://developer.apple.com/documentation/swiftui/nsviewrepresentable
private struct WindowReader: NSViewRepresentable {
    // Where to write the window.
    let host: HostWindow

    /// The AppKit view; AppKit calls `viewDidMoveToWindow` when the view is placed in a window.
    private final class Reader: NSView {
        // The shared box to write the window into.
        var host: HostWindow?
        /// Copy the window (nil when removed) into the shared box.
        override func viewDidMoveToWindow() { host?.window = window }
    }

    /// Makes the AppKit view once.
    func makeNSView(context: Context) -> NSView {
        // Make the invisible view.
        let view = Reader()
        // Give it the box to fill.
        view.host = host
        // Hand it to SwiftUI.
        return view
    }

    /// Nothing in the view depends on SwiftUI state, so there is nothing to update.
    func updateNSView(_ view: NSView, context: Context) {}
}

/// How big the trim player opens (D-139): about 70% of the visible screen, at most 2400 × 1500 points, never below the
/// 900 × 720 it opened at before.
///
/// The values are passed to `resizableSheet` (src/apple/ResizableSheet.swift). `minimum` is the smallest the user can
/// drag the sheet to; `ideal` is the older fixed size; the sheet's own rule combines the others.
enum TrimPlayerOpening {
    // The smallest the sheet may be made.
    static let minimum = CGSize(width: 720, height: 600)
    // The size it opened at before it became screen-relative.
    static let ideal = CGSize(width: 900, height: 720)
    // The share of the visible screen to open at.
    static let screenShare: CGFloat = 0.7
    // The largest default opening size.
    static let largest = CGSize(width: 2400, height: 1500)
}

/// The window sheet in which one clip is played and trimmed.
///
/// The Joining tab passes the list of clips, which one is selected, how to read and change each clip's start and
/// end text, and what to do when the user presses Done. The view shows the picture, the controls and the summary
/// of the cut the join will make, and handles keys (Space, arrows, Home, End, I, O, comma, full stop).
/// Reference: https://developer.apple.com/documentation/swiftui/view
struct TrimPlayerView: View {
    // The clips of the join, in order.
    let clips: [JoinClip]
    // The entry being shown.
    @State var selected: UUID
    /// "time" or "frames", matching the Joining tab.
    // Joining tab's unit setting: 'time' or 'frames'.
    let unit: String
    /// The kind of file the join will write: "mkv", "mp4" or "mov".
    // Decides which start rules apply.
    let destinationExtension: String
    // Returns the start and end text now stored for an entry (empty text means not set).
    let values: (UUID) -> (start: String, end: String)
    // Stores a new start and/or end for an entry; nil leaves that one unchanged, empty text clears it.
    let apply: (UUID, String?, String?) -> Void
    /// The start method asked for this section ("" for the setting's), and a way to change it.
    // Returns an entry's chosen start method, or empty for the Settings default.
    var method: (UUID) -> String = { _ in "" }
    // Stores a new start method for an entry; empty clears it.
    var chooseMethod: (UUID, String) -> Void = { _, _ in }
    /// What the engine said about each clip's length and frame rate (nil when not read), used to work out the stretches "Play the Join" plays.
    /// Remuxing has one clip and passes nothing.
    var clipFacts: (UUID) -> ClipFactsState? = { _ in nil }
    // Called when the user presses Done, to close the sheet.
    let done: () -> Void

    // What every clip's start, end and start method were when the player opened, so Cancel (Escape) can put them back (D-542).
    @State private var earlier: [UUID: (start: String, end: String, method: String)] = [:]
    // The stretches of a "Play the Join" still to play: the end of the earlier clip, then the start of the later one (D-541).
    @State private var joinSteps: [PlayRange] = []
    // True once a join preview has been played, so the note saying it is only a preview stays up.
    @State private var joinPreviewShown = false
    // The player's state, created once for this view and kept for its life.
    @StateObject private var model = TrimModel()
    // The handle of the key-event monitor, so it can be removed when the view goes away.
    @State private var monitor: Any?
    // Filled in with the sheet's window by `WindowReader`.
    @State private var host = HostWindow()

    // The selected entry's position in the list (0 when it is not found).
    private var position: Int { clips.firstIndex { $0.id == selected } ?? 0 }
    // The selected entry's file.
    private var clip: URL { clips[position].url }

    /// Seconds for a typed start or end, or nil when blank or unreadable.
    ///
    /// - Parameter text: what is stored: a frame number in "frames" mode, or a time such as 1:02:03.5, 2:03 or 90.
    /// - Parameter end: true for an end, which in frames mode means the end of that frame rather than its start.
    /// - Parameter timeline: the clip's timeline.
    /// - Returns: seconds from the first picture, or nil.
    private func seconds(_ text: String, end: Bool, _ timeline: ClipTimeline) -> Double? {
        // Ignore spaces around the text.
        let value = text.trimmingCharacters(in: .whitespaces)
        // Blank means not set.
        if value.isEmpty { return nil }
        // Frame numbers count from 1 and must lie inside the clip.
        if unit == "frames" {
            // Frame numbers must be whole and between 1 and the number of frames.
            guard let number = Int(value), number >= 1, number <= timeline.count else { return nil }
            // The picture the number names (counted from 1).
            let picture = timeline.pictures[number - 1]
            // A start is the frame's start time; an end adds the frame's duration, so the frame is included.
            return picture.time - timeline.origin + (end ? picture.duration : 0)
        }
        // Split "h:m:s" at the colons and read each part as a number (nil if a part is not a number).
        let parts = value.split(separator: ":").map { Double($0) }
        // Any unreadable part makes the whole time unreadable.
        guard !parts.contains(nil) else { return nil }
        // Fold the parts left to right, multiplying by 60 each step: 1:02:03 -> (1*60+2)*60+3 seconds.
        return parts.reduce(0) { $0 * 60 + ($1 ?? 0) }
    }

    /// The last frame to show for a kept part that ends at a time: the whole way to the end of the clip, or the frame just before the end time.
    private func lastFrame(before end: Double, _ timeline: ClipTimeline) -> Int {
        end >= timeline.length ? timeline.count - 1 : max(timeline.frame(atOrBefore: end - 0.001), 0)
    }

    /// Plays the kept part of the selected clip and stops at its end (the Play Kept Part button, D-541).
    private func playKeptPart() {
        guard let timeline = model.timeline else { return }
        // A join preview in progress is abandoned.
        joinSteps = []
        let chosen = values(selected)
        let range = KeptPart.clamped(length: timeline.length, start: seconds(chosen.start, end: false, timeline), end: seconds(chosen.end, end: true, timeline))
        // A section that keeps nothing has nothing to play.
        guard range.end > range.start else { return }
        model.playRange(from: timeline.frame(atOrBefore: range.start), to: lastFrame(before: range.end, timeline))
    }

    /// Every clip as the join preview needs it: its length and kept part. The selected clip uses its own exact picture table once read;
    /// the others use the length the engine reported (a clip with no length known keeps nothing to preview).
    private var previewClips: [PreviewClip] {
        clips.map { entry in
            let chosen = values(entry.id)
            if entry.id == selected, let timeline = model.timeline {
                return PreviewClip(length: timeline.length, keptStart: seconds(chosen.start, end: false, timeline), keptEnd: seconds(chosen.end, end: true, timeline))
            }
            return clipFacts(entry.id).flatMap { JoinClipRows.previewClip(state: $0, start: chosen.start, end: chosen.end, unit: TrimUnit(jobText: unit)) }
                ?? PreviewClip(length: 0, keptStart: nil, keptEnd: nil)
        }
    }

    /// Starts a join preview: the end of the earlier clip, then the start of the later one (the Play the Join button, D-541).
    private func startJoinPreview(_ preview: JoinPreview) {
        guard let before = preview.before, let after = preview.after else { return }
        model.stop()
        joinSteps = [before, after]
        joinPreviewShown = true
        nextJoinStep()
    }

    /// Plays the first waiting stretch, loading its clip first when it is a different file (the next step starts when the clip has loaded).
    private func nextJoinStep() {
        guard let step = joinSteps.first, clips.indices.contains(step.clip) else { joinSteps = []; return }
        // Another clip: select it, and load its file unless it is the same file (another section of it).
        if clips[step.clip].id != selected {
            let previous = clip
            selected = clips[step.clip].id
            if clips[step.clip].url != previous { model.load(clips[step.clip].url); return }
        }
        beginJoinStep(step)
    }

    /// Plays one stretch of the loaded clip.
    private func beginJoinStep(_ step: PlayRange) {
        guard let timeline = model.timeline else { return }
        model.playRange(from: timeline.frame(atOrBefore: step.from), to: lastFrame(before: step.to, timeline))
    }

    /// The Play the Join control: one button for two clips, a menu of join points for more. Hidden for a single clip.
    @ViewBuilder
    private var joinPreviewControls: some View {
        let previews = KeptPart.joinPreviews(clips: previewClips)
        if !previews.isEmpty {
            HStack(spacing: 8) {
                if previews.count == 1, let only = previews.first {
                    Button(KeptPart.previewTitle(point: 1, of: 1)) { startJoinPreview(only) }
                        .disabled(!only.isPlayable)
                        .help("Play the last 5 seconds of the first clip, then the first 5 seconds of the next (approximate)")
                } else {
                    Menu("Play the Join") {
                        ForEach(previews, id: \.point) { preview in
                            Button(KeptPart.previewTitle(point: preview.point, of: previews.count)) { startJoinPreview(preview) }
                                .disabled(!preview.isPlayable)
                        }
                    }
                    .fixedSize()
                }
                // A preview is not the finished file (D-541).
                if joinPreviewShown { Text(KeptPart.previewNote).font(.caption).foregroundStyle(.secondary) }
            }
        }
    }

    /// Puts every clip's start, end and start method back as they were when the player opened (Cancel, D-542). Nothing is changed for
    /// a clip whose range was never read at opening (the list cannot change while the player is open).
    private func putEarlierBack() {
        // Each clip in turn; empty text clears a start or an end, so a range that was blank before becomes blank again.
        for (id, before) in earlier {
            apply(id, before.start, before.end)
            chooseMethod(id, before.method)
        }
    }

    /// Sets the section's start to the frame on screen (the I key and the Set Start button).
    private func setStart() {
        // Needs a timeline.
        guard let timeline = model.timeline else { return }
        // In frames mode the number counted from 1; otherwise the time of the frame.
        let value = unit == "frames" ? String(model.frame + 1)
            // Time mode: the frame's exact start time, to nine decimal places (D-236).
            : timeline.exactLabel(of: model.frame)
        // Frame 0 is the beginning of the clip, so the start is cleared (empty text) rather than set; the end stays.
        apply(selected, model.frame == 0 ? "" : value, nil)
    }

    /// Sets the section's end to include the frame on screen (the O key and the Set End button).
    private func setEnd() {
        // Needs a timeline.
        guard let timeline = model.timeline else { return }
        // The chosen picture is included, so a time marks the moment it ends.
        // Frames mode: the frame number; time mode: the time at which this frame stops being shown.
        let value = unit == "frames" ? String(model.frame + 1)
            // Time mode: the exact moment this frame stops being shown, to nine decimal places (D-236).
            : timeline.exactEndLabel(of: model.frame)
        // The last frame is the clip's end, so the end is cleared instead; the start stays.
        apply(selected, nil, model.frame == timeline.count - 1 ? "" : value)
    }

    /// Moves to the previous or next entry in the join list.
    ///
    /// - Parameter offset: -1 for the previous entry, 1 for the next.
    private func go(_ offset: Int) {
        // The wanted entry's position; do nothing if it is off either end of the list.
        let next = position + offset
        // Do nothing at either end of the list.
        guard clips.indices.contains(next) else { return }
        // Walking to another clip by hand ends any join preview.
        joinSteps = []
        // Remember the current file before the selection changes.
        let previous = clip
        // Select the other entry.
        selected = clips[next].id
        // Another section of the same file needs no second reading.
        if clips[next].url != previous { model.load(clips[next].url) }
    }

    /// Reacts to a key press anywhere in the app while the sheet is open.
    ///
    /// - Parameter event: the key-down event.
    /// - Returns: true when the player used the key (so it is swallowed); false to let it go on to its normal target.
    /// Reference: https://developer.apple.com/documentation/appkit/nsevent
    private func handle(_ event: NSEvent) -> Bool {
        // After a time is typed and sent with Return, focus goes back to the window so that the player's own keys work
        // again at once (#68). The field still receives the Return that applies the time.
        // Conditions: this window, no alert showing, a text field being edited, and key code 36 (Return) or 76 (keypad Enter).
        if let window = host.window, event.window === window, NSApp.modalWindow == nil,
           window.firstResponder is NSTextView, event.keyCode == 36 || event.keyCode == 76 {  // keyCode 36 is Return, 76 is keypad Enter
            // Give up focus on the next turn of the event loop, after the field has seen the key.
            DispatchQueue.main.async { window.makeFirstResponder(nil) }
            // Not used: the field still gets the Return.
            return false
        }
        // Keys meant for another window, an alert or a text field are left alone.
        guard let window = host.window, event.window === window, NSApp.modalWindow == nil,
              !(window.firstResponder is NSTextView) else { return false }  // and no text field is being edited
        // Modifier keys held with this key.
        let shift = event.modifierFlags.contains(.shift)
        // Option held means a one-second jump instead of a frame step.
        let option = event.modifierFlags.contains(.option)
        // Command and Control shortcuts belong to the menus and the system.
        if event.modifierFlags.contains(.command) || event.modifierFlags.contains(.control) { return false }
        // Hardware key codes: 49 Space, 123 Left, 124 Right, 126 Up, 125 Down, 115 Home, 119 End.
        switch event.keyCode {
        // Space plays or pauses.
        case 49: model.togglePlay()
        // Left: one second back with Option, else one frame (ten with Shift).
        case 123: if option { model.jump(seconds: -1) } else { model.step(shift ? -10 : -1) }
        // Right: the same going forward.
        case 124: if option { model.jump(seconds: 1) } else { model.step(shift ? 10 : 1) }
        // Up goes to the next keyframe, Down to the previous one.
        case 126: model.keyframe(forward: true)
        // Down arrow: the previous keyframe.
        case 125: model.keyframe(forward: false)
        // Home and End: the first frame, and (Int.max is limited to the last) the last frame.
        case 115: model.show(0)
        // End: the last frame.
        case 119: model.show(Int.max)
        // Everything else is judged by the character typed.
        default:
            // Letter and punctuation keys, by the character they type without modifiers.
            switch event.charactersIgnoringModifiers?.lowercased() {
            // I and O mark the start and end, as in video editors.
            case "i": setStart()
            // O marks the end.
            case "o": setEnd()
            // Comma and full stop step one frame back and forward.
            case ",": model.step(-1)
            // Full stop steps one frame forward.
            case ".": model.step(1)
            // Any other key is not ours.
            default: return false
            }
        }
        // A key we handled.
        return true
    }

    /// The sheet's layout: a header row, the picture area, then the controls once the clip has been read.
    var body: some View {
        // The whole sheet is a vertical stack.
        VStack(alignment: .leading, spacing: 10) {
            // Header row: previous and next clip, the clip's name, and Done.
            HStack {
                // Go to the previous clip.
                Button { go(-1) } label: { Image(systemName: "chevron.left") }
                    .disabled(position == 0).help("Previous clip")  // disabled on the first clip
                // Go to the next clip.
                Button { go(1) } label: { Image(systemName: "chevron.right") }
                    .disabled(position >= clips.count - 1).help("Next clip")  // disabled on the last clip
                // The title: position in the list and the file name.
                Text("Clip \(position + 1) of \(clips.count): \(clip.lastPathComponent)")
                    .font(.headline).lineLimit(1).truncationMode(.middle).help(clip.path)  // long names are cut in the middle; the full path is the tooltip
                // Push Done to the right.
                Spacer()
                // Escape cancels: every clip's start, end and start method go back to what they were when the player opened (D-542).
                Button("Cancel") { putEarlierBack(); done() }.keyboardShortcut(.cancelAction)
                    .help("Close the player and put back the starts and ends that were there before it opened (Escape)")
                // Done, and Return, keep what was set.
                Button("Done") { done() }.keyboardShortcut(.defaultAction)
                    .help("Close the player and keep the starts and ends set here (Return)")
            }
            // The picture area: a black box with the picture, a progress note, or a message on top.
            ZStack {
                // The black backdrop.
                Color.black
                // A picture is ready: show it.
                if let picture = model.picture {
                    // Scale the picture down to fit while keeping its shape.
                    Image(nsImage: picture).resizable().scaledToFit()
                // No problem to report either: still reading.
                } else if model.problem.isEmpty {
                    // No picture yet and no problem: reading is in progress.
                    VStack { ProgressView("Reading the clip…"); ElapsedNote(what: "Reading") }.colorScheme(.dark)
                }
                // A problem is shown over the box in white.
                if !model.problem.isEmpty { Text(model.problem).foregroundStyle(.white).padding() }
            }
            // Take all the room the controls leave.
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // Report this box's size so the decoder can pick a width.
            .reportsPicturePane()
            .accessibilityLabel("Clip picture")  // read by VoiceOver
            // The controls need the timeline, so they appear after reading.
            if let timeline = model.timeline {
                // Show the controls.
                controls(timeline)
            }
        }
        .padding(16)  // 16 points of space around the sheet
        // Feed the measured picture width to the model.
        .feedsPictureWidth(to: model)
        // Make the sheet resizable, opening at about 70% of the screen (D-139).
        .resizableSheet(minWidth: TrimPlayerOpening.minimum.width, minHeight: TrimPlayerOpening.minimum.height,
                        idealWidth: TrimPlayerOpening.ideal.width, idealHeight: TrimPlayerOpening.ideal.height,
                        autosaveName: "trimPlayer", screenShare: TrimPlayerOpening.screenShare,
                        largestDefault: TrimPlayerOpening.largest)
        // An invisible view that records which window this is.
        .background(WindowReader(host: host))
        // When the sheet appears:
        .onAppear {
            // Remember every clip's range as it is now, once, so Cancel can put it back (D-542).
            if earlier.isEmpty {
                for entry in clips {
                    let now = values(entry.id)
                    earlier[entry.id] = (now.start, now.end, method(entry.id))
                }
            }
            // Load the selected clip, then listen for key presses; the monitor returns nil to swallow a used key.
            model.load(clip)
            // Listen for key presses in this app.
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                handle(event) ? nil : event  // nil swallows the event; otherwise it goes on
            }
        }
        // A clip finished loading: a join preview waiting for it goes on.
        .onChange(of: model.loadedCount) { _ in
            if let step = joinSteps.first, clips.indices.contains(step.clip), clips[step.clip].id == selected { beginJoinStep(step) }
        }
        // A stretch ended by itself: the next one plays. A pause or another action by the person ends the preview.
        .onChange(of: model.rangeEnds) { _ in
            guard !joinSteps.isEmpty else { return }
            joinSteps.removeFirst()
            nextJoinStep()
        }
        // Playing stopped for any reason other than a stretch ending: the preview is over.
        .onChange(of: model.playing) { nowPlaying in
            if !nowPlaying && !model.stoppedAtRangeEnd { joinSteps = [] }
        }
        // When the sheet goes away:
        .onDisappear {
            // Stop listening, and release the clip and all its tools.
            if let monitor { NSEvent.removeMonitor(monitor) }
            // Forget the monitor.
            monitor = nil
            // Release the clip, tools and sound.
            model.close()
        }
    }

    /// What the join will really keep, as frames and times, with a way to make an inexact start exact.
    ///
    /// Shows the frames and times the join will keep, the start method's explanation, the Start method menu, a
    /// warning when the start or end will not be as chosen (with a button to start at the next keyframe instead).
    /// - Parameter timeline: the clip's timeline.
    /// - Parameter start: the chosen start in seconds, or nil.
    /// - Parameter end: the chosen end in seconds, or nil.
    @ViewBuilder
    private func cutSummary(_ timeline: ClipTimeline, start: Double?, end: Double?) -> some View {
        // This section's own start method ("" when it follows Settings).
        let own = method(selected)
        // The method asked for: the section's own, else the Settings value for this kind of file.
        let asked = own.isEmpty ? StartChoice.setting(forExtension: destinationExtension) : own
        // How the section will begin (note: this local name hides the `method` property from here on).
        let method = timeline.startMethod(start: start, end: end, destinationExtension: destinationExtension,
                                          later: position > 0, prefer: asked)
        // The same allowance as startMethod's, for the difference between a typed time and a picture's own.
        // The frame the chosen start falls on (0 when no start).
        let wanted = start.map { timeline.frame(atOrBefore: $0 + 0.0005) } ?? 0
        // A section with an exact start is seen from the chosen picture.
        // Non-nil only for a lead-in or re-compression start.
        let exact = method.exactMessage
        // Where the kept section starts: the chosen picture when exact, else the keyframe before it.
        let from = exact != nil ? timeline.time(of: wanted) : timeline.cutStart(start)
        // Where it really ends (later than asked when pictures are stored out of order).
        let to = timeline.cutEnd(end, start: start)
        // The first and last frames kept, found from those times (the end minus 1 ms is still inside the last frame).
        let first = timeline.frame(atOrBefore: from), last = timeline.frame(atOrBefore: to - 0.001)
        // The last frame the user asked for (the clip's last when no end).
        let wantedLast = end.map { timeline.frame(atOrBefore: $0 - 0.001) } ?? timeline.count - 1
        // The headline: frame numbers counted from 1, and the times.
        Text("The new file will keep frames \(first + 1) to \(last + 1) (\(ClipTimeline.label(nanoseconds: Int64((from * 1e9).rounded()))) to "
             + "\(ClipTimeline.label(nanoseconds: Int64((to * 1e9).rounded())))).")
            .monospacedDigit()  // digits of equal width
        // The explanation of an exact start, in small grey text.
        if let exact {
            Text(exact).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)  // small grey text that wraps instead of being cut off
        }
        // The menu for choosing the start method.
        startMenu(timeline, start: start, end: end, current: method)
        // The cut matches what was asked.
        if first == wanted && last == wantedLast {
            // Say so, unless an exact-start explanation was already shown above.
            if exact == nil {
                Text("Exactly the frames you chose, without re-encoding.").font(.caption).foregroundStyle(.secondary)  // nothing to explain
            }
        } else {
            // The start is not as chosen: the start method is a keyframe start, so show why in orange.
            if first != wanted, case .keyframe(let message) = method {
                // Message and button side by side.
                HStack {
                    // Warning icon in orange; the words stay in the normal text colour so they can be read (contrast).
                    Label { Text(message) } icon: { Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange) }
                        .font(.caption)  // small text
                        .fixedSize(horizontal: false, vertical: true)  // wrap instead of being cut off
                    // Offer to move the start to the next keyframe, where a copy is exact.
                    if let next = timeline.nextKeyframe(after: wanted) {
                        // The button that moves the start to the next keyframe.
                        Button("Start at Frame \(next + 1) Instead") {
                            // Store the keyframe as the start, in the unit the Joining tab uses, and show it.
                            apply(selected, unit == "frames" ? String(next + 1)
                                  : timeline.exactLabel(of: next), nil)
                            // Jump the player to that frame.
                            model.show(next)
                        }
                        .controlSize(.small)  // small button
                    }
                }
            }
            // The end is later than chosen because of reordered pictures.
            if last != wantedLast {
                // Warn that the cut will end later than chosen.
                Label { Text("This video stores pictures out of order here, so the end is \(last - wantedLast) \(last - wantedLast == 1 ? "frame" : "frames") later.") }
                    icon: { Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange) }  // orange icon, normal text colour
                    .font(.caption)  // small text
            }
        }
    }

    /// The "Start method" menu: Automatic, and each method that can be used for this cut as it stands.
    ///
    /// - Parameter timeline: the clip's timeline.
    /// - Parameter start: the chosen start in seconds, or nil.
    /// - Parameter end: the chosen end in seconds, or nil.
    /// - Parameter current: the method now in force; the menu is not shown when it is a plain copy.
    @ViewBuilder
    private func startMenu(_ timeline: ClipTimeline, start: Double?, end: Double?, current: StartMethod) -> some View {
        // A plain copy has nothing to choose.
        if case .copy = current {} else {
            // The choices that would really give the method they name for this cut.
            let usable = StartChoice.all.filter { name in
                // Automatic is always possible.
                if name == "automatic" { return true }
                // Ask what this choice would give.
                let found = timeline.startMethod(start: start, end: end, destinationExtension: destinationExtension,
                                                 later: position > 0, prefer: name)
                // Keep it only when the result is that same kind of method (a choice that gave way to another is not offered).
                switch (name, found) {
                // A choice is offered only when it gives the method it names.
                case ("lead-in", .leadIn), ("recompress", .recompress), ("keyframe", .keyframe): return true
                // Anything else is not offered.
                default: return false
                }
            }
            // The picker and its note on one row.
            HStack {
                // A choice the menu no longer lists (the start was edited) shows as Automatic, so the picker never
                // holds a selection without a matching item. The stored choice is then cleared (see .task below).
                Picker("Start method", selection: Binding(get: { usable.contains(method(selected)) ? method(selected) : "" },
                                                          set: { chooseMethod(selected, $0) })) {
                    // The empty tag means "follow Settings".
                    Text("Automatic (from Settings)").tag("")
                    // One item for each possible method.
                    ForEach(usable.filter { $0 != "automatic" }, id: \.self) { Text(StartChoice.title($0)).tag($0) }
                }
                .frame(maxWidth: 340)  // not wider than 340 points
                // Explains that the choice applies to one section.
                Text("For this section only.").font(.caption).foregroundStyle(.secondary)
            }
            // What the menu shows is what is sent: a stored choice that the menu no longer lists is cleared, so a
            // stale one is not sent while Automatic is shown (#195).
            // `.task(id:)` runs again whenever the list of usable choices changes.
            .task(id: usable) {
                // The choice stored for this section.
                let stored = method(selected)
                // Clear it when the menu no longer lists it.
                if !stored.isEmpty && !usable.contains(stored) { chooseMethod(selected, "") }
            }
        }
    }

    /// The frame counter text: frame number, time and whether it is a keyframe.
    ///
    /// The widest form (the last frame number and the full length) reserves the width so nothing moves.
    private func position(_ timeline: ClipTimeline) -> some View {
        // The counter shows the current frame; the second text reserves the widest width.
        SteadyText(shown: "Frame \(model.frame + 1) of \(timeline.count) · \(timeline.exactLabel(of: model.frame))"
                   + (timeline.pictures[model.frame].key ? " · keyframe" : ""),
                   widest: "Frame \(timeline.count) of \(timeline.count) · \(ClipTimeline.label(nanoseconds: Int64((timeline.length * 1e9).rounded()))) · keyframe")
    }

    /// The Mute checkbox, bound to the model; muting applies from the next Play.
    private var muteSwitch: some View {
        // A checkbox bound to the model's `muted` flag.
        Toggle("Mute", isOn: $model.muted).toggleStyle(.checkbox).fixedSize()
            .help("Takes effect the next time you press Play")  // tooltip
    }

    /// The row of step and play buttons; each repeats a key the player also handles.
    private var transport: some View {
        // Group the buttons so the whole row can be placed as one item.
        Group {
            // Previous keyframe.
            Button { model.keyframe(forward: false) } label: { Image(systemName: "backward.end.alt") }
                .help("Previous keyframe (down arrow)")  // tooltip
            // Back ten frames.
            Button { model.step(-10) } label: { Image(systemName: "gobackward.10") }
                .help("Back 10 frames (Shift-left arrow)")  // tooltip
            // Back one frame.
            Button { model.step(-1) } label: { Image(systemName: "backward.frame") }
                .help("Back 1 frame (left arrow or comma)")  // tooltip
            // The play button shows a pause symbol while playing; a fixed width stops the row shifting.
            Button { model.togglePlay() } label: { Image(systemName: model.playing ? "pause.fill" : "play.fill").frame(width: 28) }
                .help("Play or pause (Space)")  // tooltip
            // Forward one frame.
            Button { model.step(1) } label: { Image(systemName: "forward.frame") }
                .help("Forward 1 frame (right arrow or full stop)")  // tooltip
            // Forward ten frames.
            Button { model.step(10) } label: { Image(systemName: "goforward.10") }
                .help("Forward 10 frames (Shift-right arrow)")  // tooltip
            // Next keyframe.
            Button { model.keyframe(forward: true) } label: { Image(systemName: "forward.end.alt") }
                .help("Next keyframe (up arrow)")  // tooltip
        }
    }

    /// The Set Start and Set End buttons, the same as the I and O keys.
    private var markButtons: some View {
        // Group the two buttons so they can be placed as one item.
        Group {
            // Same as the I key.
            Button("Set Start (I)", action: setStart).fixedSize()
            // Same as the O key.
            Button("Set End (O)", action: setEnd).fixedSize()
            // Plays only the part that will be kept (D-541).
            Button("Play Kept Part", action: playKeptPart).fixedSize()
                .help("Play from the start to the end you set, and stop there")
        }
    }

    /// The controls under the picture: position slider, transport row, start and end readouts, cut summary and key help.
    ///
    /// - Parameter timeline: the clip's timeline.
    @ViewBuilder
    private func controls(_ timeline: ClipTimeline) -> some View {
        // The start and end text stored for the selected entry.
        let chosen = values(selected)
        // The same as seconds from the first picture (nil when blank or unreadable).
        let start = seconds(chosen.start, end: false, timeline)
        // The same for the end text (an end counts to the end of its frame).
        let end = seconds(chosen.end, end: true, timeline)
        // A slider over frame numbers; dragging shows the frame under it.
        Slider(value: Binding(get: { Double(model.frame) }, set: { model.show(Int($0.rounded())) }),
               in: 0...Double(max(timeline.count - 1, 1)))
            .accessibilityLabel("Position in clip")  // read by VoiceOver
        // The kept part shaded under the position bar, with its words (D-541); nothing when the whole clip is kept.
        if let band = KeptPart.band(length: timeline.length, start: start, end: end), !band.isWhole { KeptBandView(band: band) }
        // One line when the window is wide enough, so that the picture gets the height; else two (D-139).
        ViewThatFits(in: .horizontal) {
            // First choice: everything on one row.
            HStack(spacing: 8) {
                // The play and step buttons.
                transport
                // The frame counter.
                position(timeline)
                // The Mute checkbox.
                muteSwitch
                // Pushes the mark buttons to the right.
                Spacer()
                // Set Start and Set End.
                markButtons
            }
            // Second choice, used when the first does not fit: two rows.
            VStack(alignment: .leading, spacing: 10) {
                // Counter and Mute on the first row.
                HStack { position(timeline); Spacer(); muteSwitch }
                // Buttons and mark buttons on the second row.
                HStack(spacing: 8) { transport; Spacer(); markButtons }
            }
        }
        // Play the Join, when there is more than one clip.
        joinPreviewControls
        // The start and end readouts, the summary and the key help, close together.
        VStack(alignment: .leading, spacing: 4) {
            // Readout row.
            HStack {
                // The stored start text, or a note that there is none.
                Text("Start: \(chosen.start.isEmpty ? "beginning of clip" : chosen.start)").monospacedDigit()
                // Offer Go and Clear only when a start is set.
                if !chosen.start.isEmpty {
                    // Go to the start frame (disabled when the text cannot be read); Clear removes the start.
                    Button("Go") { if let start { model.show(timeline.frame(atOrBefore: start)) } }.disabled(start == nil)
                    // Clear the start.
                    Button("Clear") { apply(selected, "", nil) }
                }
                // Start on the left, end on the right.
                Spacer()
                // The same for the end.
                Text("End: \(chosen.end.isEmpty ? "end of clip" : chosen.end)").monospacedDigit()
                // Offer Go and Clear only when an end is set.
                if !chosen.end.isEmpty {
                    // The end time marks the end of its frame, so go to the frame just before it.
                    Button("Go") { if let end { model.show(timeline.frame(atOrBefore: end - 0.001)) } }.disabled(end == nil)
                    // Clear the end.
                    Button("Clear") { apply(selected, nil, "") }
                }
            }
            // An end at or before the start is an error; otherwise show what the join will keep.
            if let start, let end, end <= start {
                // Shown in red.
                Text("The end must be after the start.").foregroundStyle(.red)
            } else {
                // A valid range: show what the join will keep.
                cutSummary(timeline, start: start, end: end)
            }
            // A reminder of the keys.
            Text("Keys: Space play · ← → one frame · Shift ten frames · Option one second · ↑ ↓ keyframes · "
                 + "Home and End · I start · O end")
                .font(.caption2).foregroundStyle(.secondary)  // small grey text
        }
    }
}


/// The kept part of a clip drawn as a shaded stretch of a thin bar, with its words beside it (D-541, #702).
/// The shading is never the only sign: the words say the same thing, and VoiceOver reads the band's value in full.
struct KeptBandView: View {
    /// The band to draw (from KeptPart.band).
    let band: KeptBand

    /// A thin grey bar with the kept stretch filled in the accent colour, and the words under it.
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            // The bar: the whole clip is the track and the kept part is the fill.
            GeometryReader { geometry in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.secondary.opacity(0.25))
                    // The kept stretch; a part that keeps nothing has no width.
                    Capsule().fill(Color.accentColor)
                        .frame(width: max(geometry.size.width * (band.endFraction - band.startFraction), band.endFraction > band.startFraction ? 2 : 0))
                        .offset(x: geometry.size.width * band.startFraction)
                }
            }
            .frame(height: 5)
            // The same thing in words.
            Text(band.words).font(.caption2).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        // One element for VoiceOver, with the value spoken in full.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Kept part of the clip")
        .accessibilityValue(band.voiceOverValue)
    }
}
