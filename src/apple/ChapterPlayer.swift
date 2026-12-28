// The player under the chapter editor: pictures by frame, sound by millisecond, and the keys that set chapter times.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How this file fits: the chapter editor (ChapterEditor.swift) owns a ChapterPlayerModel and shows a ChapterPlayerView
// under its chapter list. The view's actions (set start, set end, add, go to start, use picture) call back into the editor,
// which edits the chapter rows and sends the times to the Python worker (src/engine/chapters.py). Nothing here writes a file:
// the player only reads the source file (through TrimModel for pictures, or an FFmpeg pipe for sound) and reports positions.
// Main entry points: SoundTimeline (millisecond arithmetic), SoundPlayback and SoundModel (sound), ChapterPlayerModel
// (the one object the editor talks to) and ChapterPlayerView (the buttons, slider and keys).
// Apple documentation: SwiftUI views https://developer.apple.com/documentation/swiftui/view and AppKit key events
// https://developer.apple.com/documentation/appkit/nsevent .
// It reuses the joiner's TrimModel and ClipTimeline unchanged for files with pictures, so joining is not touched.
// A sound-only file has no pictures for ClipTimeline to count, so it gets a SoundTimeline that steps by time.
// Times go to the worker as {"frame": N} for pictures and {"ms": T} for sound; the worker turns them into the exact
// time it will write, and the editor shows that (docs/PROJECT_PLAN.md, last section).

import AppKit // NSEvent key presses, NSView and NSWindow, used for the key handling below
// AVFoundation: AVAudioEngine and AVAudioPlayerNode play the decoded sound.
import AVFoundation
// SwiftUI: the views, state and bindings of the player controls.
import SwiftUI

// Sound-only files have no pictures, so this section counts time in whole milliseconds instead of pictures.
// MARK: - Sound-only files

/// A sound file's timeline in whole milliseconds. Steps are exact, whatever the sound's packet length.
/// Stores the length of the file so every position can be kept inside 0...length. Equatable lets SwiftUI and tests
/// compare two timelines by value. It is a plain value type with no side effects.
struct SoundTimeline: Equatable {
    // The file's length in whole milliseconds; every position is an Int number of milliseconds from the start.
    let lengthMs: Int

    /// Keeps a position inside the file.
    /// - Parameter milliseconds: any position, possibly negative or past the end (a key held down, a slider drag).
    /// - Returns: the nearest position inside 0...lengthMs, so the player can never be asked to seek outside the file.
    /// max(.., 0) lifts a negative value to the start, then min(.., lengthMs) cuts a too-large value to the end.
    func clamp(_ milliseconds: Int) -> Int { min(max(milliseconds, 0), lengthMs) }

    /// The step the keys give: 1 ms, 10 ms with Shift, 100 ms with Option, 1 s with both.
    /// - Parameters:
    ///   - shift: true while the Shift key is held.
    ///   - option: true while the Option key is held.
    /// - Returns: the step in milliseconds, always positive; the caller applies the direction.
    static func step(shift: Bool, option: Bool) -> Int {
        // A switch over the tuple of both modifiers covers all four combinations, so no default case is needed.
        switch (shift, option) {
        // No modifier: the finest step, one millisecond.
        case (false, false): return 1
        // Shift alone: ten milliseconds.
        case (true, false): return 10
        // Option alone: a tenth of a second.
        case (false, true): return 100
        // Both modifiers: one second, matching the "Option-Shift" button help texts.
        case (true, true): return 1000
        }
    }

    /// The readout of a sound position. The steps are whole milliseconds, so the thousandths are exact; when the editor
    /// shows nine places the line is padded with zeros so it reads like the chapter times (D-235).
    /// - Parameters:
    ///   - milliseconds: the position; a negative value is shown as zero.
    ///   - places: decimal places wanted, 3 or more (the editor passes 9, D-278). Capped at 9 (nanoseconds).
    /// - Returns: text such as "0:01:02.500" or "0:01:02.500000000".
    static func label(_ milliseconds: Int, places: Int = 3) -> String {
        // A negative position has no meaning for a file, so it is shown as 0 rather than with a minus sign.
        let value = max(milliseconds, 0)
        // Build H:MM:SS.mmm; "%02d" pads minutes and seconds to two digits and "%03d" the thousandths to three, using integer
        // division and remainder to split the millisecond count (3,600,000 ms per hour, 60,000 per minute).
        let clock = String(format: "%d:%02d:%02d.%03d", value / 3_600_000, value / 60_000 % 60, value / 1000 % 60, value % 1000)
        // Three places are exact; for more places add zeros (the value has no finer detail), capped at nine places.
        return places > 3 ? clock + String(repeating: "0", count: min(places, 9) - 3) : clock
    }
}

/// Plays sound from a position, decoded by FFmpeg, as the trim player does. Nothing is played unless a person
/// presses Play.
/// FFmpeg runs as a child process and writes raw 32-bit float stereo at 48 kHz to a pipe; a background thread cuts that
/// FFmpeg decodes, as the trim player does, so any format FFmpeg reads can be previewed.
/// `@unchecked Sendable` is a promise that the locks below make
/// the shared state safe to touch from the background thread. See https://developer.apple.com/documentation/foundation/process
/// and https://developer.apple.com/documentation/foundation/pipe .
final class SoundPlayback: @unchecked Sendable {
    // Owns the FFmpeg child process so stop() can end it (HelperGroup is the app's helper-process tracker).
    private let helpers = HelperGroup()
    // The audio engine that mixes and plays the buffers.
    private let engine = AVAudioEngine()
    // The node that plays buffers scheduled on it; attached to the engine in init().
    private let node = AVAudioPlayerNode()
    // Standard format: 32-bit float, non-interleaved (planar), 48 kHz, 2 channels: what AVAudioPCMBuffer needs and what the FFmpeg arguments produce.
    // The force-unwrap is safe: these arguments are always a valid standard format.
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    // Protects the `stopped` flag, which is read by the decoding thread and written by stop().
    private let lock = NSLock()
    // Serialises scheduling with stop(), so a buffer is never scheduled on an engine that is shutting down.
    private let soundLock = NSLock()
    // True once stop() has been called; the decoding thread watches it to quit.
    private var stopped = false
    /// Called once, from another thread, when FFmpeg gave no sound at all.
    // The owner sets this closure; it is optional because nobody listens until Play is pressed.
    var onSilence: (@Sendable () -> Void)?

    /// Sets up the audio graph once: node into engine, node to the main mixer in the player format.
    init() {
        // Registers the player node with the engine so it can be connected.
        engine.attach(node)
        // Connects the node to the engine's main mixer, which feeds the speakers.
        engine.connect(node, to: engine.mainMixerNode, format: format)
    }

    /// True once `stop()` has run. Read under the lock because the decoding thread and the main thread both use it.
    // Thread-safe read of `stopped`: take the lock, read, and release it on exit (defer runs when the block ends).
    private var isStopped: Bool { lock.lock(); defer { lock.unlock() }; return stopped }

    /// Starts decoding and playing from a position.
    /// - Parameters:
    ///   - source: the media file to read; FFmpeg picks its first audio stream.
    ///   - seconds: where to start, in seconds from the start of the file.
    ///   - muted: when true nothing is decoded or played (the mute box only takes effect on the next Play).
    /// Side effects: starts an FFmpeg process and a detached thread; calls `onSilence` if FFmpeg gives no sound.
    func start(_ source: URL, from seconds: Double, muted: Bool) {
        // Without FFmpeg there is nothing to decode with: tell the owner there is no sound and quit.
        guard let ffmpeg = MediaTools.find("ffmpeg") else { onSilence?(); return }
        // A child process and the pipe its output comes through.
        let process = Process(), pipe = Pipe()
        // Run the FFmpeg that was found.
        process.executableURL = ffmpeg
        // Arguments: quiet logs, no stdin, seek to the start before opening the input (fast), the file, first audio stream only
        // (the "?" makes a file with no audio stream not an error), no pictures, stereo, 48 kHz, raw f32 little-endian to stdout.
        process.arguments = ["-v", "error", "-nostdin", "-ss", String(format: "%.6f", max(seconds, 0))] + MediaTools.inputFormat(for: source) + ["-i", source.path,
                             "-map", "0:a:0?", "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "pipe:1"]
        // FFmpeg's decoded sound goes into the pipe.
        process.standardOutput = pipe
        // Its error text is thrown away; a failure shows up as an empty pipe, which is reported as silence.
        process.standardError = FileHandle.nullDevice
        // The engine starts first, so no sound is decoded when it cannot be played.
        // Start the engine, then the process. `try?` turns a thrown error into nil, so a failure of either ends the function
        // quietly (the guard's else branch); `muted` also stops here so nothing is decoded.
        guard !muted, (try? engine.start()) != nil, (try? helpers.start(process)) != nil else { return }
        // Close our copy of the write end, otherwise the read end would never see end-of-file when FFmpeg exits.
        try? pipe.fileHandleForWriting.close()
        // The read end of the pipe: this is where the decoded sound arrives.
        let audio = pipe.fileHandleForReading
        // A counting semaphore limiting how many buffers are queued in the player at once.
        let slots = DispatchSemaphore(value: 0)
        // Start with eight free slots; each scheduled buffer takes one and gives it back when it has finished playing.
        for _ in 0..<8 { slots.signal() }
        // A detached thread does the blocking reads, so the main thread stays free. `[weak self]` stops the thread keeping the object alive.
        Thread.detachNewThread { [weak self] in
            // Bytes read from the pipe that do not yet make a whole buffer.
            var buffer = Data()
            // Whether any sound has arrived; if none ever does, the file has no playable audio.
            var heard = false
            // One buffer is 4800 frames x 2 channels x 4 bytes (Float32) = 38,400 bytes, which is 0.1 s at 48 kHz.
            let chunk = 4800 * 8
            // Loop while the object still exists and has not been stopped (`while let self` unwraps the weak reference).
            while let self, !self.isStopped {
                // Blocks until some bytes arrive; an empty result means end of the stream.
                let block = audio.availableData
                // End of stream: if nothing was ever heard, report silence; either way leave the loop.
                if block.isEmpty { if !heard && !self.isStopped { self.onSilence?() }; break }
                // Remember that sound arrived.
                heard = true
                // Add the new bytes to those left over from the last read.
                buffer.append(block)
                // Cut as many whole buffers out of the bytes as there are.
                while buffer.count >= chunk && !self.isStopped {
                    // Make a buffer for 4800 frames; if memory is refused, the thread ends (return).
                    guard let sound = AVAudioPCMBuffer(pcmFormat: self.format, frameCapacity: 4800) else { return }
                    // Say how many frames of it are filled.
                    sound.frameLength = 4800
                    // Look at the first `chunk` bytes as raw memory.
                    buffer.prefix(chunk).withUnsafeBytes { bytes in
                        // View the bytes as Float32 values (interleaved left, right, left, right).
                        let values = bytes.bindMemory(to: Float.self)
                        // Split the interleaved samples into the two planar channel arrays AVAudioPCMBuffer wants.
                        for n in 0..<4800 {
                            // Left channel sample n is the even-numbered value.
                            sound.floatChannelData![0][n] = values[2 * n]
                            // Right channel sample n is the odd-numbered value.
                            sound.floatChannelData![1][n] = values[2 * n + 1]
                        }
                    }
                    // Drop the bytes just used.
                    buffer.removeFirst(chunk)
                    // Wait for a free slot, checking every 0.1 s whether stop() was called so the thread cannot hang.
                    while slots.wait(timeout: .now() + 0.1) == .timedOut { if self.isStopped { return } }
                    // Take the lock so stop() cannot shut the engine down halfway through scheduling.
                    self.soundLock.lock()
                    // Only schedule if still wanted.
                    if !self.isStopped {
                        // Queue the buffer; when it finishes playing the completion closure gives the slot back.
                        self.node.scheduleBuffer(sound) { slots.signal() }
                        // Start playing the first time a buffer is queued, if the engine is running.
                        if !self.node.isPlaying && self.engine.isRunning { self.node.play() }
                    }
                    // Release the lock.
                    self.soundLock.unlock()
                }
            }
        }
    }

    /// Stops the sound at once: flags the thread to quit, ends FFmpeg, stops the node and the engine. Safe to call twice.
    func stop() {
        // Set the flag under its lock so the decoding thread sees it.
        lock.lock(); stopped = true; lock.unlock()
        // End the FFmpeg process (this also makes the thread's blocked read return).
        helpers.end()
        // Wait for any scheduling in progress, and release at the end of the function.
        soundLock.lock(); defer { soundLock.unlock() }
        // Stop the player node, dropping queued buffers.
        node.stop()
        // Stop the engine, releasing the audio hardware.
        engine.stop()
    }
}

/// The state of the sound player for one file.
/// Main-actor bound because SwiftUI reads these values to draw; the Published properties redraw the view when they change.
/// See https://developer.apple.com/documentation/swiftui/observedobject .
@MainActor
final class SoundModel: ObservableObject {
    // The file's length as a timeline; nil until the file is accepted, and nil again when it cannot be previewed.
    @Published private(set) var timeline: SoundTimeline?
    // The shown position in whole milliseconds.
    @Published private(set) var positionMs = 0
    // True while sound is playing.
    @Published private(set) var playing = false
    // A plain-English reason the file cannot be played, or "" when there is none.
    @Published private(set) var problem = ""
    // The mute box; read when Play is pressed, so changing it mid-play waits for the next Play.
    @Published var muted = false

    // The file being shown; readable from outside, set only here.
    private(set) var source: URL?
    // The running player, or nil when stopped.
    private var playback: SoundPlayback?
    // The timer that moves the position while playing.
    private var clock: Timer?
    // The position when Play was pressed; the playing position is this plus the time elapsed.
    private var playStartMs = 0
    // The wall-clock time Play was pressed.
    private var playStartDate: Date?

    /// Loads a file: stops anything playing, resets the state and works out the timeline.
    /// - Parameters:
    ///   - url: the sound file.
    ///   - durationNanoseconds: its length from the worker's read of the file, or nil when unknown.
    /// Sets `problem` instead of `timeline` when FFmpeg is missing or the length is unknown.
    func load(_ url: URL, durationNanoseconds: Int64?) {
        // Stop any earlier playback first.
        stop()
        // Remember the file.
        source = url
        // Start from the beginning.
        positionMs = 0
        // Forget the old timeline until the new one is accepted.
        timeline = nil
        // Clear any old message.
        problem = ""
        // FFmpeg is the only decoder, so without it nothing can be played.
        guard MediaTools.find("ffmpeg") != nil else {
            // Tell the person how to fix it (the Set Up Tools item installs the tools).
            problem = "FFmpeg is not installed. Use Set Up Tools."
            // Nothing more can be done.
            return
        }
        // A missing or zero length gives no timeline to move along.
        guard let durationNanoseconds, durationNanoseconds > 0 else {
            // Say so plainly; typed chapter times still work.
            problem = "The length of this file is not known."
            // Stop here with no timeline.
            return
        }
        // Convert nanoseconds to whole milliseconds (integer division drops the remainder) and make the timeline.
        timeline = SoundTimeline(lengthMs: Int(durationNanoseconds / 1_000_000))
    }

    /// Moves to a position, stopping playback first (playing resumes only when Play is pressed again).
    /// - Parameter milliseconds: the wanted position; it is kept inside the file.
    func seek(_ milliseconds: Int) {
        // Nothing to move in until a file is loaded.
        guard let timeline else { return }
        // A seek while playing would leave the clock and the sound apart, so stop first.
        if playing { stop() }
        // Store the clamped position.
        positionMs = timeline.clamp(milliseconds)
    }

    /// Moves by an amount from the current position. A negative amount goes back.
    /// - Parameter milliseconds: the signed distance.
    func step(_ milliseconds: Int) { seek(positionMs + milliseconds) }

    /// Starts or pauses playing.
    /// Starting makes a SoundPlayback, sets a 30-per-second timer to move the readout, and starts FFmpeg at the position.
    func togglePlay() {
        // Needs a loaded file; otherwise the key or button does nothing.
        guard let timeline, let source else { return }
        // Playing already: this press means pause.
        if playing { stop(); return }
        // Pressing Play at the very end restarts from the beginning.
        if positionMs >= timeline.lengthMs { positionMs = 0 }
        // A new player each time, so no state is left over from earlier plays.
        let player = SoundPlayback()
        // If FFmpeg gives no sound, hop to the main actor and report it (the callback arrives on another thread).
        player.onSilence = { [weak self] in
            // Task { @MainActor } runs the closure on the main thread, where the Published values may be changed.
            Task { @MainActor in
                // Ignore the report when the object has gone or playback already stopped.
                guard let self, self.playing else { return }
                // Stop the clock and player.
                self.stop()
                // Say why nothing is heard.
                self.problem = "No sound could be played from this file."
            }
        }
        // Keep the player so stop() can end it.
        playback = player
        // Show the pause button.
        playing = true
        // Clear any old message.
        problem = ""
        // Remember where this play began.
        playStartMs = positionMs
        // And when, for the clock.
        playStartDate = Date()
        // Start decoding from the position in seconds (milliseconds / 1000); the mute choice is read now.
        player.start(source, from: Double(positionMs) / 1000, muted: muted)
        // A repeating timer at 30 times a second keeps the readout moving.
        clock = Timer.scheduledTimer(withTimeInterval: 1.0 / 30, repeats: true) { [weak self] _ in
            // Each tick runs on the main actor.
            Task { @MainActor in self?.tick() }
        }
    }

    /// Moves the readout to match the time since Play was pressed. Runs from the timer; ends playback at the end of the file.
    private func tick() {
        // Only while playing, with a timeline and a start time.
        guard playing, let timeline, let playStartDate else { return }
        // Milliseconds since Play, from the clock (timeIntervalSince gives seconds).
        let elapsed = Int(Date().timeIntervalSince(playStartDate) * 1000)
        // New position, never beyond the end.
        positionMs = min(playStartMs + elapsed, timeline.lengthMs)
        // At the end, stop.
        if positionMs >= timeline.lengthMs { stop() }
    }

    /// Stops playing and removes the timer and player. Safe to call when not playing.
    func stop() {
        // Stop the repeating timer.
        clock?.invalidate()
        // Drop it so it is not stopped twice.
        clock = nil
        // Ask the player to end FFmpeg and the engine.
        playback?.stop()
        // Drop the player.
        playback = nil
        // Show the play button.
        playing = false
    }

    /// Closes the file: stops and forgets it (used when the editor closes or loads another file).
    func close() {
        // Stop sound first.
        stop()
        // Forget the file.
        source = nil
        // And the timeline.
        timeline = nil
    }
}

// One object for the editor to talk to, whichever kind of file it holds.
// MARK: - One player for either kind of file

/// What the editor asks of the player, whether the file has pictures or only sound.
/// It forwards to TrimModel (pictures, shared with the joiner) or SoundModel (sound only) according to `hasVideo`, and
/// gives positions to the editor as nanoseconds, the same unit the worker uses for chapter times.
@MainActor
final class ChapterPlayerModel: ObservableObject {
    // The picture player (frame-exact, shared with the joiner's trim view; not changed for chapters).
    let video = TrimModel()
    // The sound player used when the file has no pictures.
    let sound = SoundModel()
    // True when the file has pictures; decides which of the two is used.
    @Published private(set) var hasVideo = true
    // The file shown, or nil when none.
    @Published private(set) var source: URL?
    /// The worker's name of the output the editor is working for ("mkv", "mp3" and so on). It no longer changes the
    /// position readout, which always shows nine places (D-278). Set by the editor when it loads the file.
    // A plain stored variable; not Published because the view does not need to redraw when it changes.
    var output = "mkv"

    /// Decimal places for the position readout: nine, like the chapter times in the list (D-278).
    // A computed property that always answers 9 (D-278); kept as a property so the editor and the views share one source.
    var places: Int { 9 }

    /// Loads a file into the right player.
    /// - Parameters:
    ///   - url: the media file.
    ///   - hasVideo: true to use the picture player, false for sound only.
    ///   - durationNanoseconds: the length, used only for sound files.
    func load(_ url: URL, hasVideo: Bool, durationNanoseconds: Int64?) {
        // Close whatever was open first.
        close()
        // Remember the file.
        source = url
        // Remember which kind of player to use (`self.` because the parameter has the same name).
        self.hasVideo = hasVideo
        // Pictures: TrimModel reads the picture table itself. Sound: SoundModel needs the length given here.
        if hasVideo { video.load(url) } else { sound.load(url, durationNanoseconds: durationNanoseconds) }
    }

    /// Closes both players and forgets the file.
    func close() {
        // Close the picture player.
        video.close()
        // Close the sound player.
        sound.close()
        // Forget the file.
        source = nil
    }

    /// Why the file cannot be previewed, or "" when it can (or is still being read).
    /// A message only counts while there is no timeline; once the file is ready a leftover message would be misleading.
    var problem: String {
        // Picture file: the picture player's message while its timeline is missing.
        if hasVideo { return video.timeline == nil ? video.problem : "" }
        // Sound file: the same rule for the sound player.
        return sound.timeline == nil ? sound.problem : ""
    }

    /// True when the active player (pictures or sound) has built its timeline and can be used.
    // Ready when the active player has built its timeline.
    var isReady: Bool { hasVideo ? video.timeline != nil : sound.timeline != nil }
    /// True while the active player is playing.
    // Playing state of whichever player is active.
    var playing: Bool { hasVideo ? video.playing : sound.playing }

    /// The time of the shown picture or sound position, as the worker should read it.
    /// - Returns: {"frame": N} for pictures or {"ms": T} for sound (see the file header), or nil when nothing is loaded.
    func startTime() -> ChapterTime? {
        // Picture file: the shown picture number, so the worker finds the exact time itself.
        if hasVideo { return video.timeline == nil ? nil : .frame(video.frame) }
        // Sound file: the position in milliseconds; the worker rounds it for the output format.
        return sound.timeline == nil ? nil : .milliseconds(Double(sound.positionMs))
    }

    /// The end of the shown picture (the moment the next one starts), or the sound position.
    /// - Returns: a chapter time, or nil when nothing is loaded. For the last picture the end is the end of the file.
    func endTime() -> ChapterTime? {
        // Picture files only.
        if hasVideo {
            // No timeline yet, so no end.
            guard let timeline = video.timeline else { return nil }
            // Not the last picture: the end is where the next picture starts, expressed as that picture's number.
            if video.frame + 1 < timeline.count { return .frame(video.frame + 1) }
            // The last picture has no next one, so compute its end as start + length.
            let picture = timeline.pictures[video.frame]
            // The exact end of the last picture, from the file's own whole-number times (D-235).
            if let start = picture.exactNs, let length = picture.exactDurationNs { return .nanoseconds(start + length) }
            // No whole-number times: the end to the nearest nanosecond from the decimal times.
            // Add start and duration (seconds), scale to nanoseconds and round to the nearest whole nanosecond.
            return .nanoseconds(Int64(((picture.time + picture.duration) * 1_000_000_000).rounded()))
        }
        // Sound has no length per position, so its end is the same position.
        return sound.timeline == nil ? nil : .milliseconds(Double(sound.positionMs))
    }

    /// Nanoseconds of a picture number, from the file's own picture times. Nil before the table is read.
    /// Only a loaded timeline with that picture number gives an answer.
    func nanoseconds(ofFrame frame: Int) -> Int64? {
        // Only a loaded timeline that has that picture number gives an answer; anything else is nil.
        guard let timeline = video.timeline, timeline.pictures.indices.contains(frame) else { return nil }
        // The whole-number time from the file when there is one (D-235), else the decimal time to the nearest nanosecond.
        return timeline.pictures[frame].exactNs ?? Int64((timeline.pictures[frame].time * 1_000_000_000).rounded())
    }

    /// The picture shown at a time, counted from 0, and whether the time falls exactly on that picture's start.
    /// - Parameter time: nanoseconds from the start of the file.
    /// - Returns: the picture number and whether the time is exactly on it, or nil when no pictures are loaded.
    func frame(atNanoseconds time: Int64) -> (number: Int, exact: Bool)? {
        // No picture table yet.
        guard let timeline = video.timeline else { return nil }
        // With exact picture times, "on a picture" means exactly on it, the same test as the worker's `not-on-a-frame` (D-235).
        if let number = timeline.frame(atOrBeforeExact: time) { return (number, timeline.pictures[number].exactNs == time) }
        // Without them (an unusual file), the old test: within half a millisecond of the picture's decimal time.
        // Nanoseconds to seconds.
        let seconds = Double(time) / 1_000_000_000
        // The origin is the first picture's time; the table counts from it.
        let number = timeline.frame(atOrBefore: seconds - timeline.origin)
        // The picture found, to read its decimal time.
        let picture = timeline.pictures[number]
        // Exactly on it means within half a millisecond (0.0005 s), the tolerance of decimal times.
        return (number, abs(picture.time - seconds) < 0.0005)
    }

    /// Moves the player to a time.
    /// - Parameter time: nanoseconds from the start of the file. Pictures snap to the picture shown at or before it.
    func seek(toNanoseconds time: Int64) {
        // Picture or sound?
        if hasVideo {
            // Show that picture if the time can be placed.
            if let found = frame(atNanoseconds: time) { video.show(found.number) }
        } else {
            // Sound: nanoseconds to whole milliseconds (the 1,000,000 divisor), truncating.
            sound.seek(Int(time / 1_000_000))
        }
    }

    /// The position as nanoseconds, for the marks and for "Add chapter here".
    var positionNanoseconds: Int64? {
        // Picture file: the shown picture's own time.
        if hasVideo { return nanoseconds(ofFrame: video.frame) }
        // Sound file: milliseconds x 1,000,000, widened to Int64 first so it cannot overflow.
        return sound.timeline == nil ? nil : Int64(sound.positionMs) * 1_000_000
    }

    /// Length of the file in seconds on the same clock as `positionNanoseconds`.
    /// A floor of 0.001 s stops a division by zero in `fraction(ofNanoseconds:)`.
    var spanSeconds: Double {
        // Picture file: the length of the picture timeline, with the floor.
        if hasVideo, let timeline = video.timeline { return max(timeline.length, 0.001) }
        // Sound file: milliseconds to seconds, with the floor.
        if let timeline = sound.timeline { return max(Double(timeline.lengthMs) / 1000, 0.001) }
        // Nothing loaded: 1 keeps later divisions harmless.
        return 1
    }

    /// Where a time falls along the slider, 0 to 1.
    /// - Parameter time: nanoseconds on the same clock as `positionNanoseconds`.
    func fraction(ofNanoseconds time: Int64) -> Double {
        // Nanoseconds to seconds.
        var seconds = Double(time) / 1_000_000_000
        // Picture times are counted from the first picture, so remove that origin first.
        if hasVideo, let timeline = video.timeline { seconds -= timeline.origin }
        // Divide by the span and force the answer into 0...1 so a mark can never be drawn outside the slider.
        return min(max(seconds / spanSeconds, 0), 1)
    }

    /// Play or pause whichever player is active.
    func togglePlay() { if hasVideo { video.togglePlay() } else { sound.togglePlay() } }

    /// One step of the keys: a picture (or 10) for video, 1 ms (10, 100, 1000) for sound.
    /// - Parameters:
    ///   - forward: true for the right arrow, false for the left.
    ///   - shift: Shift held (ten pictures, or ten milliseconds).
    ///   - option: Option held (one second).
    func step(forward: Bool, shift: Bool, option: Bool) {
        // +1 or -1 so one code path handles both directions.
        let sign = forward ? 1 : -1
        // Picture files first.
        if hasVideo {
            // Option jumps one second; otherwise one picture, or ten with Shift.
            if option { video.jump(seconds: Double(sign)) } else { video.step(sign * (shift ? 10 : 1)) }
        } else {
            // Sound steps by the table in SoundTimeline.step.
            sound.step(sign * SoundTimeline.step(shift: shift, option: option))
        }
    }

    /// One fixed step, used by the comma and full stop keys: a picture or a millisecond.
    /// - Parameter amount: the signed number of pictures (video) or milliseconds (sound).
    func stepOnce(_ amount: Int) { if hasVideo { video.step(amount) } else { sound.step(amount) } }
}

// The editor's side of the player: the callbacks and the enabled flags.
// MARK: - What the buttons and keys do

/// The editor's side of the player's actions.
/// The editor fills this in with closures that edit the selected chapter; the view only calls them and never edits chapters itself.
struct ChapterPlayerActions {
    // Sets the selected chapter's start to the shown position (key I).
    var setStart: () -> Void
    // Sets the selected chapter's end to the shown picture's end or position (key O).
    var setEnd: () -> Void
    // Adds a new chapter at the shown position (key N).
    var addHere: () -> Void
    // Jumps the player to the selected chapter's start (key G).
    var goToStart: () -> Void
    /// Uses the shown picture as the chapter picture of the chapter that holds its time (video files only).
    // A closure with no input and no output, called when the person presses the button or the key.
    var usePicture: () -> Void
    /// False when nothing is selected or the selected row cannot be edited.
    // Whether set start / set end are allowed now.
    var canSet: Bool
    // Whether a chapter can be added now.
    var canAdd: Bool
    // Whether go-to-start is allowed now.
    var canGo: Bool
    // Whether use-picture is allowed now.
    var canPicture: Bool
}

/// The window the player is in, so that keys meant for another window or a text field are left alone.
/// An invisible AppKit view that reports which window it sits in. See
/// https://developer.apple.com/documentation/swiftui/nsviewrepresentable .
private struct PlayerWindowReader: NSViewRepresentable {
    // The shared box the window is written into.
    let host: HostWindow

    /// The AppKit view that notices when it is added to a window.
    private final class Reader: NSView {
        // The box to fill in; weakly typed as optional because it is set right after creation.
        var host: HostWindow?
        // AppKit calls this when the view joins (or leaves) a window; copy that window into the box.
        /// AppKit calls this when the view is added to or removed from a window; it copies the window into the shared box.
        override func viewDidMoveToWindow() { host?.window = window }
    }

    /// Makes the AppKit view SwiftUI will place in the layout.
    func makeNSView(context: Context) -> NSView {
        // Create the helper view.
        let view = Reader()
        // Hand it the box.
        view.host = host
        // Return it to SwiftUI.
        return view
    }

    /// Nothing to update: the view never changes after it is made.
    func updateNSView(_ view: NSView, context: Context) {}
}

/// The player: picture (or the sound bar), a slider with a mark at every chapter start, stepping, and the actions that
/// set a chapter's times. Keys (when no text field has the keyboard): Space plays; Left and Right step by one picture,
/// or by 1 ms for sound, with Shift for ten, Option for a second (100 ms for sound); I sets the chapter's start, O its
/// end, N adds a chapter, G goes to the selected chapter's start. Every one also has a button and a menu item.
/// See https://developer.apple.com/documentation/swiftui/view .
struct ChapterPlayerView: View {
    // The one player object the editor owns.
    let player: ChapterPlayerModel
    /// Observed here, so that the buttons follow the player as it loads. They are the player's own models.
    // The picture player model, observed so the buttons and picture follow it.
    @ObservedObject var video: TrimModel
    // Same idea for the sound player; ObservedObject redraws this view when the model's Published values change.
    @ObservedObject var sound: SoundModel
    /// Chapter starts, in nanoseconds, for the marks on the slider.
    // Chapter starts in nanoseconds, drawn as ticks on the slider.
    let marks: [Int64]
    // The editor's callbacks and enabled flags.
    let actions: ChapterPlayerActions

    // The handle of the key-event monitor, so it can be removed.
    @State private var monitor: Any?
    // The window box filled in by PlayerWindowReader.
    @State private var host = HostWindow()
    // Whether the player has the keyboard focus (arrow keys and Space only work then).
    @FocusState private var focused: Bool

    /// The player controls as a SwiftUI view body.
    /// The player's layout: the picture or sound part, then a line that lists the keys.
    var body: some View {
        // A vertical stack, left aligned, six points between rows.
        VStack(alignment: .leading, spacing: 6) {
            // Pictures or sound?
            if player.hasVideo {
                // Picture part, given the shared buttons as type-erased views.
                VideoPart(player: player, video: video, marks: marks, focus: $focused, setting: AnyView(settingButtons),
                          using: AnyView(usingButtons))
            } else {
                // Sound part, same shape.
                SoundPart(player: player, sound: sound, marks: marks, focus: $focused, setting: AnyView(settingButtons),
                          using: AnyView(usingButtons))
            }
            // The key hint line depends on the kind of file because the steps differ.
            Text(player.hasVideo
                 ? "Keys: Space play · \u{2190} \u{2192} one picture · Shift ten · Option one second · I start · O end · N add · G go to start · P picture"
                 : "Keys: Space play · \u{2190} \u{2192} 1 ms · Shift 10 ms · Option 100 ms · both one second · I start · O end · N add · G go to start")
                // Small, grey text that wraps to as many lines as it needs (fixedSize on the vertical axis).
                .font(.caption2).foregroundStyle(.secondary)
                // Lets the hint line grow downward instead of being cut to one line.
                .fixedSize(horizontal: false, vertical: true)
        }
        // Tells the picture pane how wide the pictures are so the layout can match it.
        .feedsPictureWidth(to: video)
        // Makes the view able to take the keyboard focus.
        .focusable()
        // Ties the focus state to this view.
        .focused($focused)
        // Puts the invisible window reader behind the view.
        .background(PlayerWindowReader(host: host))
        // When the view appears, start watching key presses.
        .onAppear {
            // A local monitor sees key-down events of this app only, before the normal handling.
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                // Our handler returns true when it used the key; returning nil swallows the event, otherwise the event goes on.
                handle(event) ? nil : event
            }
        }
        // When the view goes away, stop watching so keys are not caught by a dead view.
        .onDisappear {
            // Remove the monitor if there is one.
            if let monitor { NSEvent.removeMonitor(monitor) }
            // And forget it.
            monitor = nil
        }
    }

    /// The buttons that set times from the shown position.
    // A group so the three buttons can be passed around as one view.
    /// The buttons that set times from the shown position.
    private var settingButtons: some View {
        // A Group has no layout of its own; it only lets the three buttons be returned as one view.
        Group {
            // Disabled until the player is ready and a chapter can be changed.
            Button("Set Start Here (I)", action: actions.setStart)
                // Greyed out until the player is ready and the editor says the selected chapter can be changed.
                .disabled(!player.isReady || !actions.canSet)
                // Screen-reader text for the button.
                .accessibilityLabel("Set the selected chapter's start to the shown position")
            // Set end button, same rules.
            Button("Set End Here (O)", action: actions.setEnd)
                // Same enabling rule as Set Start.
                .disabled(!player.isReady || !actions.canSet)
                // Screen-reader text; the end is the end of the shown picture (the moment the next one starts) or the shown sound position.
                .accessibilityLabel("Set the selected chapter's end to the end of the shown picture or the shown position")
            // Add button needs "can add" rather than "can set".
            Button("Add Chapter Here (N)", action: actions.addHere)
                // Greyed out unless a chapter can be added.
                .disabled(!player.isReady || !actions.canAdd)
                // Screen-reader text.
                .accessibilityLabel("Add a chapter that starts at the shown position")
        }
    }

    /// The buttons that go to a chapter and take its picture.
    // A group, as above.
    /// The buttons that go to a chapter and use its picture.
    private var usingButtons: some View {
        // A Group, as above, so the two buttons are returned as one view.
        Group {
            // Go to start needs a selected chapter.
            Button("Go to Start (G)", action: actions.goToStart)
                // Greyed out unless a chapter is selected.
                .disabled(!player.isReady || !actions.canGo)
                // Screen-reader text.
                .accessibilityLabel("Go to the start of the selected chapter")
            // Picture button: video only, and only when a chapter can take a picture.
            Button("Use Frame at Marker (P)", action: actions.usePicture)
                // Disabled for sound files and when no chapter can take a picture.
                .disabled(!player.isReady || !player.hasVideo || !actions.canPicture)
                // Tooltip: explains why the button is unavailable for sound.
                .help(player.hasVideo ? "Use the shown picture as the chapter picture of the chapter that holds this time."
                                      : "Sound files have no pictures to take a frame from.")
                // Screen-reader text.
                .accessibilityLabel("Use the shown picture as the chapter picture")
        }
    }

    /// Handles a key. True means it was used. Arrow keys and Space act only while the player has the keyboard, so
    /// the chapter tree still moves with the arrow keys; I, O, N and G work anywhere except in a text field.
    /// - Parameter event: the key-down event from the monitor.
    /// - Returns: true when the key was used (the event is then dropped), false to let it carry on.
    private func handle(_ event: NSEvent) -> Bool {
        // Ignore the key unless it is for the window this player is in, no modal window is running and the person is not typing in a text field.
        guard let window = host.window, event.window === window, NSApp.modalWindow == nil,
              // Do not handle keys while a text field is being edited: an NSTextView is the field editor AppKit uses for typing.
              !(window.firstResponder is NSTextView) else { return false }
        // Command and Control combinations belong to menus and the system, so leave them alone.
        if event.modifierFlags.contains(.command) || event.modifierFlags.contains(.control) { return false }
        // Is Shift held?
        let shift = event.modifierFlags.contains(.shift)
        // Is Option held?
        let option = event.modifierFlags.contains(.option)
        // The key as a lower-case letter, ignoring Shift and Option so the same key always means the same thing.
        switch event.charactersIgnoringModifiers?.lowercased() {
        // I: set the start; `where !option` skips the key when Option is held. Return true because the key was recognised even if the action was disabled.
        case "i" where !option: if player.isReady && actions.canSet { actions.setStart() }; return true
        // O: set the end.
        case "o" where !option: if player.isReady && actions.canSet { actions.setEnd() }; return true
        // N: add a chapter here.
        case "n" where !option: if player.isReady && actions.canAdd { actions.addHere() }; return true
        // G: go to the selected chapter's start.
        case "g" where !option: if player.isReady && actions.canGo { actions.goToStart() }; return true
        // P: use the shown picture, video files only.
        case "p" where !option: if player.isReady && player.hasVideo && actions.canPicture { actions.usePicture() }; return true
        // Any other letter falls through to the focus-dependent keys below.
        default: break
        }
        // Arrow keys and Space only work while the player has focus, so the chapter list can still use the arrows.
        guard focused else { return false }
        // Switch on the hardware key code (these are the Mac virtual key codes).
        switch event.keyCode {
        // 49 is the Space bar.
        case 49: player.togglePlay()
        // 123 is the left arrow.
        case 123: player.step(forward: false, shift: shift, option: option)
        // 124 is the right arrow.
        case 124: player.step(forward: true, shift: shift, option: option)
        // 126 is the up arrow: next keyframe (video only).
        case 126 where player.hasVideo: player.video.keyframe(forward: true)
        // 125 is the down arrow: previous keyframe.
        case 125 where player.hasVideo: player.video.keyframe(forward: false)
        // 115 is Home: first picture, or the start of the sound.
        case 115: if player.hasVideo { player.video.show(0) } else { player.sound.seek(0) }
        // 119 is End: last picture (show() clamps Int.max to the last picture), or the end of the sound (Int.max / 2 is clamped by seek; it is halved so that the seek arithmetic cannot overflow).
        case 119: if player.hasVideo { player.video.show(Int.max) } else { player.sound.seek(Int.max / 2) }
        // Other keys: look at the character instead.
        default:
            // The comma and full stop step by one.
            switch event.charactersIgnoringModifiers {
            // Comma: one back.
            case ",": player.stepOnce(-1)
            // Full stop: one forward.
            case ".": player.stepOnce(1)
            // Any other key is not ours; return false so the event is not swallowed.
            default: return false
            }
        }
        // Reaching here means a key was used.
        return true
    }
}

/// The player's buttons on one line when the pane is wide enough, else on two, else with the position on a line of its
/// own, so that nothing is cut off in a narrow pane and no height is wasted in a wide one (D-139).
/// Generic over the position and transport views so the picture and sound parts can give their own.
private struct PlayerControls<Position: View, Transport: View>: View {
    // The two groups of action buttons, as type-erased views.
    let setting: AnyView
    // The buttons that go to a chapter or use a picture.
    let using: AnyView
    // The position readout view.
    let position: Position
    // The play and step buttons.
    let transport: Transport

    /// The button rows laid out for the width that is available.
    var body: some View {
        // ViewThatFits tries each layout in turn and uses the first that fits the width.
        ViewThatFits(in: .horizontal) {
            // Widest layout: everything on one line.
            HStack(spacing: 8) {
                // The readout at its natural size so it is never squeezed.
                position.fixedSize()
                // The play and step buttons.
                transport
                // A thin divider between groups.
                Divider().frame(height: 16)
                // The setting buttons.
                setting
                // The go-to and picture buttons.
                using
                // Pushes everything to the left.
                Spacer(minLength: 0)
            }
            // Middle layout: readout and transport on one line, the action buttons below.
            VStack(alignment: .leading, spacing: 6) {
                // Position on the left, transport on the right.
                HStack(spacing: 8) { position.fixedSize(); Spacer(minLength: 8); transport }
                // The two action groups side by side.
                HStack { setting; using }
            }
            // Narrowest layout: one group per line.
            VStack(alignment: .leading, spacing: 6) {
                // Readout on its own line.
                position
                // Transport.
                HStack(spacing: 8) { transport }
                // Setting buttons.
                HStack { setting }
                // Using buttons.
                HStack { using }
            }
        }
        // Small controls to save room.
        .controlSize(.small)
    }
}

/// The buttons alone, while there is no position to step through.
private struct PlayerActionRows: View {
    // The buttons that set times.
    let setting: AnyView
    // The two button groups.
    let using: AnyView

    /// The button rows (buttons only, no position readout) laid out for the width.
    // Same ViewThatFits idea with two layouts.
    /// The buttons alone, laid out for the width that is available.
    var body: some View {
        // ViewThatFits picks the first of its children that fits in the width given.
        ViewThatFits(in: .horizontal) {
            // Both groups on one line if it fits.
            HStack { setting; using }
            // Else one group per line.
            VStack(alignment: .leading, spacing: 6) { HStack { setting }; HStack { using } }
        }
        // Small controls.
        .controlSize(.small)
    }
}

/// A slider with a small tick at every chapter start, so the person sees where the chapters are.
/// The ticks are drawn under the slider and hidden from VoiceOver, which reads the slider only.
private struct MarkedSlider: View {
    // The slider value, shared with the owner of the state.
    @Binding var value: Double
    // The lowest and highest value.
    let range: ClosedRange<Double>
    // Where the chapter starts fall, each 0 to 1.
    let fractions: [Double]
    // Screen-reader name of the slider.
    let label: String
    // Screen-reader reading of the current value.
    let valueText: String

    /// The slider with the chapter ticks drawn under it.
    var body: some View {
        // Layers the ticks and the slider on top of each other.
        ZStack {
            // GeometryReader gives the width so ticks can be placed.
            GeometryReader { box in
                // One tick per chapter start; offset is the index, giving each tick a stable identity.
                ForEach(Array(fractions.enumerated()), id: \.offset) { _, fraction in
                    // A thin rectangle.
                    Rectangle()
                        // In the accent colour.
                        .fill(Color.accentColor)
                        // Two points wide, ten tall.
                        .frame(width: 2, height: 10)
                        // Place it along the track: 8 points in from each end then the fraction of the remaining width (the reason for 8 is not recorded).
                        .position(x: 8 + (box.size.width - 16) * fraction, y: box.size.height - 5)
                }
            }
            // The ticks are decoration for VoiceOver.
            .accessibilityHidden(true)
            // The slider itself.
            Slider(value: $value, in: range)
                // Spoken name.
                .accessibilityLabel(label)
                // Spoken value.
                .accessibilityValue(valueText)
        }
        // Fixed height so the layout does not jump.
        .frame(height: 28)
    }
}

/// The picture half of the player: the picture, a slider with marks, the readout and the buttons.
private struct VideoPart: View {
    // The model object for the editor.
    let player: ChapterPlayerModel
    // Picture player, observed so the view redraws.
    @ObservedObject var video: TrimModel
    // Chapter starts for the marks.
    let marks: [Int64]
    // The focus flag shared with the parent view.
    var focus: FocusState<Bool>.Binding
    // The buttons that set times.
    let setting: AnyView
    // The buttons that go to a chapter or use a picture.
    let using: AnyView

    /// The time readout of a picture, counted from the first picture, with the editor's number of decimal places (D-235).
    /// - Parameters:
    ///   - timeline: the picture table.
    ///   - frame: the picture number from 0.
    /// - Returns: text such as "0:00:01.001000000".
    private func readout(_ timeline: ClipTimeline, _ frame: Int) -> String {
        // The exact time when the file gave one, otherwise the decimal time turned into nanoseconds.
        // Exact whole-number time if present; else seconds x 1e9 rounded to the nearest nanosecond.
        let nanoseconds = timeline.exactTime(of: frame) ?? Int64((timeline.time(of: frame) * 1e9).rounded())
        // Format with the shared formatter so it matches the chapter list.
        return ClipTimeline.label(nanoseconds: nanoseconds, places: player.places)
    }

    /// The picture area, slider and controls.
    /// Draws the picture, then the slider and controls when the table is ready.
    var body: some View {
        // A black background with the picture on top.
        ZStack {
            // Black behind the picture, as a cinema screen.
            Color.black
            // A picture to show?
            if let picture = video.picture {
                // Fit it inside the pane without distorting it.
                Image(nsImage: picture).resizable().scaledToFit()
            // Otherwise (no picture): a spinner while the file is read, or a message.
            } else if video.problem.isEmpty {
                // No picture yet and no problem: still reading.
                // A spinner with an elapsed-time note, forced to the dark scheme because the background is black.
                VStack { ProgressView("Reading the file…"); ElapsedNote(what: "Reading") }.colorScheme(.dark)
            }
            // No table and a problem: the file cannot be previewed, but typing chapter times still works.
            if video.timeline == nil && !video.problem.isEmpty {
                // Say so.
                Text("This file cannot be previewed here (\(video.problem)). You can still type the chapter times.")
                    // White text on black.
                    .foregroundStyle(.white).padding()
            // Otherwise: the timeline exists, but a problem message is to be shown.
            } else if !video.problem.isEmpty {
                // A problem while the table exists (for example a failed picture read).
                // Show the message.
                Text(video.problem).foregroundStyle(.white).padding()
            }
        }
        // Take all the width and as much height as is offered, but at least 120 points.
        .frame(maxWidth: .infinity, minHeight: 120, maxHeight: .infinity)
        // Reports the pane's size so the editor can fit the layout.
        .reportsPicturePane()
        // Make the whole area clickable, not only the picture.
        .contentShape(Rectangle())
        // A click gives the player the keyboard focus so Space and arrows work.
        .onTapGesture { focus.wrappedValue = true }
        // Screen-reader description.
        .accessibilityLabel("Picture from the file")
        // The slider and buttons exist only when the table is ready.
        if let timeline = video.timeline {
            // A Binding turns the picture number into the slider value and back: reading gives the number, writing rounds to the nearest picture and shows it.
            MarkedSlider(value: Binding(get: { Double(video.frame) }, set: { video.show(Int($0.rounded())) }),
                         // Slider range: first to last picture (at least one step so the range is never empty).
                         range: 0...Double(max(timeline.count - 1, 1)),
                         // Chapter marks as fractions along the slider.
                         fractions: marks.map { player.fraction(ofNanoseconds: $0) },
                         // Screen-reader name.
                         label: "Position in the file",
                         // Screen-reader value: picture n of N and its time.
                         valueText: "Picture \(video.frame + 1) of \(timeline.count), \(readout(timeline, video.frame))")
            // The readout and the buttons, laid out by PlayerControls.
            PlayerControls(setting: setting, using: using,
                           // The readout shows the picture number and time; SteadyText keeps its width constant by measuring the widest text.
                           position: SteadyText(shown: "Picture \(video.frame + 1) of \(timeline.count) · \(readout(timeline, video.frame))",
                                                // Widest possible text: the last picture number and the file's length.
                                                widest: "Picture \(timeline.count) of \(timeline.count) · \(ClipTimeline.label(nanoseconds: Int64((timeline.length * 1e9).rounded()), places: player.places))"),
                           // The transport buttons.
                           transport: Group {
                               // Back ten pictures.
                               Button { video.step(-10) } label: { Image(systemName: "gobackward.10") }
                                   .help("Back 10 pictures (Shift-left arrow)").accessibilityLabel("Back ten pictures")
                               // Back one picture.
                               Button { video.step(-1) } label: { Image(systemName: "backward.frame") }
                                   .help("Back 1 picture (left arrow)").accessibilityLabel("Back one picture")
                               // Play or pause; the icon follows the state.
                               Button { video.togglePlay() } label: { Image(systemName: video.playing ? "pause.fill" : "play.fill").frame(width: 24) }
                                   .help("Play or pause (Space)").accessibilityLabel(video.playing ? "Pause" : "Play")
                               // Forward one picture.
                               Button { video.step(1) } label: { Image(systemName: "forward.frame") }
                                   .help("Forward 1 picture (right arrow)").accessibilityLabel("Forward one picture")
                               // Forward ten pictures.
                               Button { video.step(10) } label: { Image(systemName: "goforward.10") }
                                   .help("Forward 10 pictures (Shift-right arrow)").accessibilityLabel("Forward ten pictures")
                               // The mute box; changes apply at the next Play.
                               Toggle("Mute", isOn: $video.muted).toggleStyle(.checkbox).fixedSize()
                                   .help("Takes effect the next time you press Play")
                           })
        } else {
            // No table yet: show only the action buttons, with no position to step through.
            PlayerActionRows(setting: setting, using: using)
        }
    }
}

/// The sound half of the player: a position display (a waveform symbol and the time), a slider with marks, and buttons.
private struct SoundPart: View {
    // The model object for the editor.
    let player: ChapterPlayerModel
    // Sound player, observed so the view redraws.
    @ObservedObject var sound: SoundModel
    // Chapter starts for the marks.
    let marks: [Int64]
    // The focus flag shared with the parent view.
    var focus: FocusState<Bool>.Binding
    // The buttons that set times.
    let setting: AnyView
    // The buttons that go to a chapter.
    let using: AnyView

    /// Draws the position display, then the slider and controls when the length is known.
    var body: some View {
        // A vertical stack.
        VStack(alignment: .leading, spacing: 6) {
            // A panel for the symbol and time.
            ZStack {
                // A grey rounded rectangle.
                RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.15))
                // Show the position once the length is known.
                if sound.timeline != nil {
                    // Symbol over time.
                    VStack(spacing: 4) {
                        // A waveform symbol, hidden from VoiceOver as decoration.
                        Image(systemName: "waveform").font(.largeTitle).foregroundStyle(.secondary).accessibilityHidden(true)
                        // The position text with digits of fixed width so it does not jitter.
                        Text(SoundTimeline.label(sound.positionMs, places: player.places)).font(.title2.monospacedDigit())
                    }
                }
                // A message, if any.
                if !sound.problem.isEmpty {
                    // Before the length is known the text explains that the file cannot be previewed; afterwards it shows the player's message.
                    Text(sound.timeline == nil
                         ? "This file cannot be previewed here (\(sound.problem)) You can still type the chapter times."
                         : sound.problem)
                        // Inset the message.
                        .padding()
                }
            }
            // Fill the width, at least 90 points tall.
            .frame(maxWidth: .infinity, minHeight: 90, maxHeight: .infinity)
            // Make the whole panel clickable.
            .contentShape(Rectangle())
            // A click gives the keyboard focus so Space and arrows work.
            .onTapGesture { focus.wrappedValue = true }
            // Screen-reader description.
            .accessibilityLabel("Sound position")
            // The slider and buttons exist only when the length is known.
            if let timeline = sound.timeline {
                // Binding: reading gives milliseconds, writing seeks to the nearest millisecond.
                MarkedSlider(value: Binding(get: { Double(sound.positionMs) }, set: { sound.seek(Int($0.rounded())) }),
                             // Range 0 to the length (at least 1).
                             range: 0...Double(max(timeline.lengthMs, 1)),
                             // Chapter marks as fractions along the slider.
                             fractions: marks.map { player.fraction(ofNanoseconds: $0) },
                             // Screen-reader name.
                             label: "Position in the file",
                             // Screen-reader value.
                             valueText: SoundTimeline.label(sound.positionMs, places: player.places))
                // The readout (position of length) and the buttons.
                PlayerControls(setting: setting, using: using,
                               // Position text such as "0:00:01.000 of 0:03:20.000".
                               position: Text("\(SoundTimeline.label(sound.positionMs, places: player.places)) of \(SoundTimeline.label(timeline.lengthMs, places: player.places))").monospacedDigit(),
                               // The transport buttons.
                               transport: Group {
                                   // Back one second.
                                   Button { sound.step(-1000) } label: { Image(systemName: "gobackward") }
                                       .help("Back 1 second (Option-Shift-left arrow)").accessibilityLabel("Back one second")
                                   // Back one millisecond.
                                   Button { sound.step(-1) } label: { Image(systemName: "backward.frame") }
                                       .help("Back 1 millisecond (left arrow)").accessibilityLabel("Back one millisecond")
                                   // Play or pause; the icon follows the state.
                                   Button { sound.togglePlay() } label: { Image(systemName: sound.playing ? "pause.fill" : "play.fill").frame(width: 24) }
                                       .help("Play or pause (Space)").accessibilityLabel(sound.playing ? "Pause" : "Play")
                                   // Forward one millisecond.
                                   Button { sound.step(1) } label: { Image(systemName: "forward.frame") }
                                       .help("Forward 1 millisecond (right arrow)").accessibilityLabel("Forward one millisecond")
                                   // Forward one second.
                                   Button { sound.step(1000) } label: { Image(systemName: "goforward") }
                                       .help("Forward 1 second (Option-Shift-right arrow)").accessibilityLabel("Forward one second")
                                   // The mute box; changes apply at the next Play.
                                   Toggle("Mute", isOn: $sound.muted).toggleStyle(.checkbox).fixedSize()
                                       .help("Takes effect the next time you press Play")
                               })
            } else {
                // No length yet: show only the action buttons.
                PlayerActionRows(setting: setting, using: using)
            }
        }
    }
}
