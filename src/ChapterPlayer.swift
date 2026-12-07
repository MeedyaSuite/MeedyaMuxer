// The player under the chapter editor: pictures by frame, sound by millisecond, and the keys that set chapter times.
// Copyright © 2026 MWBM Partners. All rights reserved.

// It reuses the joiner's TrimModel and ClipTimeline unchanged for files with pictures, so joining is not touched.
// A sound-only file has no pictures for ClipTimeline to count, so it gets a SoundTimeline that steps by time.
// Times go to the worker as {"frame": N} for pictures and {"ms": T} for sound; the worker turns them into the exact
// time it will write, and the editor shows that (docs/PROJECT_PLAN.md, last section).

import AppKit
import AVFoundation
import SwiftUI

// MARK: - Sound-only files

/// A sound file's timeline in whole milliseconds. Steps are exact, whatever the sound's packet length.
struct SoundTimeline: Equatable {
    let lengthMs: Int

    func clamp(_ milliseconds: Int) -> Int { min(max(milliseconds, 0), lengthMs) }

    /// The step the keys give: 1 ms, 10 ms with Shift, 100 ms with Option, 1 s with both.
    static func step(shift: Bool, option: Bool) -> Int {
        switch (shift, option) {
        case (false, false): return 1
        case (true, false): return 10
        case (false, true): return 100
        case (true, true): return 1000
        }
    }

    /// The readout of a sound position. The steps are whole milliseconds, so the thousandths are exact; when the editor
    /// shows nine places the line is padded with zeros so it reads like the chapter times (D-235).
    static func label(_ milliseconds: Int, places: Int = 3) -> String {
        let value = max(milliseconds, 0)
        let clock = String(format: "%d:%02d:%02d.%03d", value / 3_600_000, value / 60_000 % 60, value / 1000 % 60, value % 1000)
        return places > 3 ? clock + String(repeating: "0", count: min(places, 9) - 3) : clock
    }
}

/// Plays sound from a position, decoded by FFmpeg, as the trim player does. Nothing is played unless a person
/// presses Play.
final class SoundPlayback: @unchecked Sendable {
    private let helpers = HelperGroup()
    private let engine = AVAudioEngine()
    private let node = AVAudioPlayerNode()
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    private let lock = NSLock()
    private let soundLock = NSLock()
    private var stopped = false
    /// Called once, from another thread, when FFmpeg gave no sound at all.
    var onSilence: (@Sendable () -> Void)?

    init() {
        engine.attach(node)
        engine.connect(node, to: engine.mainMixerNode, format: format)
    }

    private var isStopped: Bool { lock.lock(); defer { lock.unlock() }; return stopped }

    func start(_ source: URL, from seconds: Double, muted: Bool) {
        guard let ffmpeg = MediaTools.find("ffmpeg") else { onSilence?(); return }
        let process = Process(), pipe = Pipe()
        process.executableURL = ffmpeg
        process.arguments = ["-v", "error", "-nostdin", "-ss", String(format: "%.6f", max(seconds, 0)), "-i", source.path,
                             "-map", "0:a:0?", "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "pipe:1"]
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        // The engine starts first, so no sound is decoded when it cannot be played.
        guard !muted, (try? engine.start()) != nil, (try? helpers.start(process)) != nil else { return }
        try? pipe.fileHandleForWriting.close()
        let audio = pipe.fileHandleForReading
        let slots = DispatchSemaphore(value: 0)
        for _ in 0..<8 { slots.signal() }
        Thread.detachNewThread { [weak self] in
            var buffer = Data()
            var heard = false
            let chunk = 4800 * 8
            while let self, !self.isStopped {
                let block = audio.availableData
                if block.isEmpty { if !heard && !self.isStopped { self.onSilence?() }; break }
                heard = true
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

    func stop() {
        lock.lock(); stopped = true; lock.unlock()
        helpers.end()
        soundLock.lock(); defer { soundLock.unlock() }
        node.stop()
        engine.stop()
    }
}

/// The state of the sound player for one file.
@MainActor
final class SoundModel: ObservableObject {
    @Published private(set) var timeline: SoundTimeline?
    @Published private(set) var positionMs = 0
    @Published private(set) var playing = false
    @Published private(set) var problem = ""
    @Published var muted = false

    private(set) var source: URL?
    private var playback: SoundPlayback?
    private var clock: Timer?
    private var playStartMs = 0
    private var playStartDate: Date?

    func load(_ url: URL, durationNanoseconds: Int64?) {
        stop()
        source = url
        positionMs = 0
        timeline = nil
        problem = ""
        guard MediaTools.find("ffmpeg") != nil else {
            problem = "FFmpeg is not installed. Use Set Up Tools."
            return
        }
        guard let durationNanoseconds, durationNanoseconds > 0 else {
            problem = "The length of this file is not known."
            return
        }
        timeline = SoundTimeline(lengthMs: Int(durationNanoseconds / 1_000_000))
    }

    func seek(_ milliseconds: Int) {
        guard let timeline else { return }
        if playing { stop() }
        positionMs = timeline.clamp(milliseconds)
    }

    func step(_ milliseconds: Int) { seek(positionMs + milliseconds) }

    func togglePlay() {
        guard let timeline, let source else { return }
        if playing { stop(); return }
        if positionMs >= timeline.lengthMs { positionMs = 0 }
        let player = SoundPlayback()
        player.onSilence = { [weak self] in
            Task { @MainActor in
                guard let self, self.playing else { return }
                self.stop()
                self.problem = "No sound could be played from this file."
            }
        }
        playback = player
        playing = true
        problem = ""
        playStartMs = positionMs
        playStartDate = Date()
        player.start(source, from: Double(positionMs) / 1000, muted: muted)
        clock = Timer.scheduledTimer(withTimeInterval: 1.0 / 30, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
    }

    private func tick() {
        guard playing, let timeline, let playStartDate else { return }
        let elapsed = Int(Date().timeIntervalSince(playStartDate) * 1000)
        positionMs = min(playStartMs + elapsed, timeline.lengthMs)
        if positionMs >= timeline.lengthMs { stop() }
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
        source = nil
        timeline = nil
    }
}

// MARK: - One player for either kind of file

/// What the editor asks of the player, whether the file has pictures or only sound.
@MainActor
final class ChapterPlayerModel: ObservableObject {
    let video = TrimModel()
    let sound = SoundModel()
    @Published private(set) var hasVideo = true
    @Published private(set) var source: URL?
    /// The worker's name of the output the editor is working for ("mkv", "mp3" and so on); decides how many decimal
    /// places the position readout shows (D-235). Set by the editor when it loads the file.
    var output = "mkv"

    /// Decimal places for the position readout: the same as the chapter times in the list.
    var places: Int { ChapterClock.places(for: output, alwaysNine: ChapterClock.alwaysNine) }

    func load(_ url: URL, hasVideo: Bool, durationNanoseconds: Int64?) {
        close()
        source = url
        self.hasVideo = hasVideo
        if hasVideo { video.load(url) } else { sound.load(url, durationNanoseconds: durationNanoseconds) }
    }

    func close() {
        video.close()
        sound.close()
        source = nil
    }

    /// Why the file cannot be previewed, or "" when it can (or is still being read).
    var problem: String {
        if hasVideo { return video.timeline == nil ? video.problem : "" }
        return sound.timeline == nil ? sound.problem : ""
    }

    var isReady: Bool { hasVideo ? video.timeline != nil : sound.timeline != nil }
    var playing: Bool { hasVideo ? video.playing : sound.playing }

    /// The time of the shown picture or sound position, as the worker should read it.
    func startTime() -> ChapterTime? {
        if hasVideo { return video.timeline == nil ? nil : .frame(video.frame) }
        return sound.timeline == nil ? nil : .milliseconds(Double(sound.positionMs))
    }

    /// The end of the shown picture (the moment the next one starts), or the sound position.
    func endTime() -> ChapterTime? {
        if hasVideo {
            guard let timeline = video.timeline else { return nil }
            if video.frame + 1 < timeline.count { return .frame(video.frame + 1) }
            let picture = timeline.pictures[video.frame]
            // The exact end of the last picture, from the file's own whole-number times (D-235).
            if let start = picture.exactNs, let length = picture.exactDurationNs { return .nanoseconds(start + length) }
            // No whole-number times: the end to the nearest nanosecond from the decimal times.
            return .nanoseconds(Int64(((picture.time + picture.duration) * 1_000_000_000).rounded()))
        }
        return sound.timeline == nil ? nil : .milliseconds(Double(sound.positionMs))
    }

    /// Nanoseconds of a picture number, from the file's own picture times. Nil before the table is read.
    func nanoseconds(ofFrame frame: Int) -> Int64? {
        guard let timeline = video.timeline, timeline.pictures.indices.contains(frame) else { return nil }
        // The whole-number time from the file when there is one (D-235), else the decimal time to the nearest nanosecond.
        return timeline.pictures[frame].exactNs ?? Int64((timeline.pictures[frame].time * 1_000_000_000).rounded())
    }

    /// The picture shown at a time, counted from 0, and whether the time falls exactly on that picture's start.
    func frame(atNanoseconds time: Int64) -> (number: Int, exact: Bool)? {
        guard let timeline = video.timeline else { return nil }
        // With exact picture times, "on a picture" means exactly on it, the same test as the worker's `not-on-a-frame` (D-235).
        if let number = timeline.frame(atOrBeforeExact: time) { return (number, timeline.pictures[number].exactNs == time) }
        // Without them (an unusual file), the old test: within half a millisecond of the picture's decimal time.
        let seconds = Double(time) / 1_000_000_000
        let number = timeline.frame(atOrBefore: seconds - timeline.origin)
        let picture = timeline.pictures[number]
        return (number, abs(picture.time - seconds) < 0.0005)
    }

    func seek(toNanoseconds time: Int64) {
        if hasVideo {
            if let found = frame(atNanoseconds: time) { video.show(found.number) }
        } else {
            sound.seek(Int(time / 1_000_000))
        }
    }

    /// The position as nanoseconds, for the marks and for "Add chapter here".
    var positionNanoseconds: Int64? {
        if hasVideo { return nanoseconds(ofFrame: video.frame) }
        return sound.timeline == nil ? nil : Int64(sound.positionMs) * 1_000_000
    }

    /// Length of the file in seconds on the same clock as `positionNanoseconds`.
    var spanSeconds: Double {
        if hasVideo, let timeline = video.timeline { return max(timeline.length, 0.001) }
        if let timeline = sound.timeline { return max(Double(timeline.lengthMs) / 1000, 0.001) }
        return 1
    }

    /// Where a time falls along the slider, 0 to 1.
    func fraction(ofNanoseconds time: Int64) -> Double {
        var seconds = Double(time) / 1_000_000_000
        if hasVideo, let timeline = video.timeline { seconds -= timeline.origin }
        return min(max(seconds / spanSeconds, 0), 1)
    }

    func togglePlay() { if hasVideo { video.togglePlay() } else { sound.togglePlay() } }

    /// One step of the keys: a picture (or 10) for video, 1 ms (10, 100, 1000) for sound.
    func step(forward: Bool, shift: Bool, option: Bool) {
        let sign = forward ? 1 : -1
        if hasVideo {
            if option { video.jump(seconds: Double(sign)) } else { video.step(sign * (shift ? 10 : 1)) }
        } else {
            sound.step(sign * SoundTimeline.step(shift: shift, option: option))
        }
    }

    func stepOnce(_ amount: Int) { if hasVideo { video.step(amount) } else { sound.step(amount) } }
}

// MARK: - What the buttons and keys do

/// The editor's side of the player's actions.
struct ChapterPlayerActions {
    var setStart: () -> Void
    var setEnd: () -> Void
    var addHere: () -> Void
    var goToStart: () -> Void
    /// Uses the shown picture as the chapter picture of the chapter that holds its time (video files only).
    var usePicture: () -> Void
    /// False when nothing is selected or the selected row cannot be edited.
    var canSet: Bool
    var canAdd: Bool
    var canGo: Bool
    var canPicture: Bool
}

/// The window the player is in, so that keys meant for another window or a text field are left alone.
private struct PlayerWindowReader: NSViewRepresentable {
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

/// The player: picture (or the sound bar), a slider with a mark at every chapter start, stepping, and the actions that
/// set a chapter's times. Keys (when no text field has the keyboard): Space plays; Left and Right step by one picture,
/// or by 1 ms for sound, with Shift for ten, Option for a second (100 ms for sound); I sets the chapter's start, O its
/// end, N adds a chapter, G goes to the selected chapter's start. Every one also has a button and a menu item.
struct ChapterPlayerView: View {
    let player: ChapterPlayerModel
    /// Observed here, so that the buttons follow the player as it loads. They are the player's own models.
    @ObservedObject var video: TrimModel
    @ObservedObject var sound: SoundModel
    /// Chapter starts, in nanoseconds, for the marks on the slider.
    let marks: [Int64]
    let actions: ChapterPlayerActions

    @State private var monitor: Any?
    @State private var host = HostWindow()
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if player.hasVideo {
                VideoPart(player: player, video: video, marks: marks, focus: $focused, setting: AnyView(settingButtons),
                          using: AnyView(usingButtons))
            } else {
                SoundPart(player: player, sound: sound, marks: marks, focus: $focused, setting: AnyView(settingButtons),
                          using: AnyView(usingButtons))
            }
            Text(player.hasVideo
                 ? "Keys: Space play · \u{2190} \u{2192} one picture · Shift ten · Option one second · I start · O end · N add · G go to start · P picture"
                 : "Keys: Space play · \u{2190} \u{2192} 1 ms · Shift 10 ms · Option 100 ms · both one second · I start · O end · N add · G go to start")
                .font(.caption2).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .feedsPictureWidth(to: video)
        .focusable()
        .focused($focused)
        .background(PlayerWindowReader(host: host))
        .onAppear {
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                handle(event) ? nil : event
            }
        }
        .onDisappear {
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
        }
    }

    /// The buttons that set times from the shown position.
    private var settingButtons: some View {
        Group {
            Button("Set Start Here (I)", action: actions.setStart)
                .disabled(!player.isReady || !actions.canSet)
                .accessibilityLabel("Set the selected chapter's start to the shown position")
            Button("Set End Here (O)", action: actions.setEnd)
                .disabled(!player.isReady || !actions.canSet)
                .accessibilityLabel("Set the selected chapter's end to the end of the shown picture or the shown position")
            Button("Add Chapter Here (N)", action: actions.addHere)
                .disabled(!player.isReady || !actions.canAdd)
                .accessibilityLabel("Add a chapter that starts at the shown position")
        }
    }

    /// The buttons that go to a chapter and take its picture.
    private var usingButtons: some View {
        Group {
            Button("Go to Start (G)", action: actions.goToStart)
                .disabled(!player.isReady || !actions.canGo)
                .accessibilityLabel("Go to the start of the selected chapter")
            Button("Use Frame at Marker (P)", action: actions.usePicture)
                .disabled(!player.isReady || !player.hasVideo || !actions.canPicture)
                .help(player.hasVideo ? "Use the shown picture as the chapter picture of the chapter that holds this time."
                                      : "Sound files have no pictures to take a frame from.")
                .accessibilityLabel("Use the shown picture as the chapter picture")
        }
    }

    /// Handles a key. True means it was used. Arrow keys and Space act only while the player has the keyboard, so
    /// the chapter tree still moves with the arrow keys; I, O, N and G work anywhere except in a text field.
    private func handle(_ event: NSEvent) -> Bool {
        guard let window = host.window, event.window === window, NSApp.modalWindow == nil,
              !(window.firstResponder is NSTextView) else { return false }
        if event.modifierFlags.contains(.command) || event.modifierFlags.contains(.control) { return false }
        let shift = event.modifierFlags.contains(.shift)
        let option = event.modifierFlags.contains(.option)
        switch event.charactersIgnoringModifiers?.lowercased() {
        case "i" where !option: if player.isReady && actions.canSet { actions.setStart() }; return true
        case "o" where !option: if player.isReady && actions.canSet { actions.setEnd() }; return true
        case "n" where !option: if player.isReady && actions.canAdd { actions.addHere() }; return true
        case "g" where !option: if player.isReady && actions.canGo { actions.goToStart() }; return true
        case "p" where !option: if player.isReady && player.hasVideo && actions.canPicture { actions.usePicture() }; return true
        default: break
        }
        guard focused else { return false }
        switch event.keyCode {
        case 49: player.togglePlay()
        case 123: player.step(forward: false, shift: shift, option: option)
        case 124: player.step(forward: true, shift: shift, option: option)
        case 126 where player.hasVideo: player.video.keyframe(forward: true)
        case 125 where player.hasVideo: player.video.keyframe(forward: false)
        case 115: if player.hasVideo { player.video.show(0) } else { player.sound.seek(0) }
        case 119: if player.hasVideo { player.video.show(Int.max) } else { player.sound.seek(Int.max / 2) }
        default:
            switch event.charactersIgnoringModifiers {
            case ",": player.stepOnce(-1)
            case ".": player.stepOnce(1)
            default: return false
            }
        }
        return true
    }
}

/// The player's buttons on one line when the pane is wide enough, else on two, else with the position on a line of its
/// own, so that nothing is cut off in a narrow pane and no height is wasted in a wide one (D-139).
private struct PlayerControls<Position: View, Transport: View>: View {
    let setting: AnyView
    let using: AnyView
    let position: Position
    let transport: Transport

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) {
                position.fixedSize()
                transport
                Divider().frame(height: 16)
                setting
                using
                Spacer(minLength: 0)
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) { position.fixedSize(); Spacer(minLength: 8); transport }
                HStack { setting; using }
            }
            VStack(alignment: .leading, spacing: 6) {
                position
                HStack(spacing: 8) { transport }
                HStack { setting }
                HStack { using }
            }
        }
        .controlSize(.small)
    }
}

/// The buttons alone, while there is no position to step through.
private struct PlayerActionRows: View {
    let setting: AnyView
    let using: AnyView

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack { setting; using }
            VStack(alignment: .leading, spacing: 6) { HStack { setting }; HStack { using } }
        }
        .controlSize(.small)
    }
}

/// A slider with a small tick at every chapter start, so the person sees where the chapters are.
private struct MarkedSlider: View {
    @Binding var value: Double
    let range: ClosedRange<Double>
    let fractions: [Double]
    let label: String
    let valueText: String

    var body: some View {
        ZStack {
            GeometryReader { box in
                ForEach(Array(fractions.enumerated()), id: \.offset) { _, fraction in
                    Rectangle()
                        .fill(Color.accentColor)
                        .frame(width: 2, height: 10)
                        .position(x: 8 + (box.size.width - 16) * fraction, y: box.size.height - 5)
                }
            }
            .accessibilityHidden(true)
            Slider(value: $value, in: range)
                .accessibilityLabel(label)
                .accessibilityValue(valueText)
        }
        .frame(height: 28)
    }
}

private struct VideoPart: View {
    let player: ChapterPlayerModel
    @ObservedObject var video: TrimModel
    let marks: [Int64]
    var focus: FocusState<Bool>.Binding
    let setting: AnyView
    let using: AnyView

    /// The time readout of a picture, counted from the first picture, with the editor's number of decimal places (D-235).
    private func readout(_ timeline: ClipTimeline, _ frame: Int) -> String {
        // The exact time when the file gave one, otherwise the decimal time turned into nanoseconds.
        let nanoseconds = timeline.exactTime(of: frame) ?? Int64((timeline.time(of: frame) * 1e9).rounded())
        return ClipTimeline.label(nanoseconds: nanoseconds, places: player.places)
    }

    var body: some View {
        ZStack {
            Color.black
            if let picture = video.picture {
                Image(nsImage: picture).resizable().scaledToFit()
            } else if video.problem.isEmpty {
                VStack { ProgressView("Reading the file…"); ElapsedNote(what: "Reading") }.colorScheme(.dark)
            }
            if video.timeline == nil && !video.problem.isEmpty {
                Text("This file cannot be previewed here (\(video.problem)). You can still type the chapter times.")
                    .foregroundStyle(.white).padding()
            } else if !video.problem.isEmpty {
                Text(video.problem).foregroundStyle(.white).padding()
            }
        }
        .frame(maxWidth: .infinity, minHeight: 120, maxHeight: .infinity)
        .reportsPicturePane()
        .contentShape(Rectangle())
        .onTapGesture { focus.wrappedValue = true }
        .accessibilityLabel("Picture from the file")
        if let timeline = video.timeline {
            MarkedSlider(value: Binding(get: { Double(video.frame) }, set: { video.show(Int($0.rounded())) }),
                         range: 0...Double(max(timeline.count - 1, 1)),
                         fractions: marks.map { player.fraction(ofNanoseconds: $0) },
                         label: "Position in the file",
                         valueText: "Picture \(video.frame + 1) of \(timeline.count), \(readout(timeline, video.frame))")
            PlayerControls(setting: setting, using: using,
                           position: SteadyText(shown: "Picture \(video.frame + 1) of \(timeline.count) · \(readout(timeline, video.frame))",
                                                widest: "Picture \(timeline.count) of \(timeline.count) · \(ClipTimeline.label(nanoseconds: Int64((timeline.length * 1e9).rounded()), places: player.places))"),
                           transport: Group {
                               Button { video.step(-10) } label: { Image(systemName: "gobackward.10") }
                                   .help("Back 10 pictures (Shift-left arrow)").accessibilityLabel("Back ten pictures")
                               Button { video.step(-1) } label: { Image(systemName: "backward.frame") }
                                   .help("Back 1 picture (left arrow)").accessibilityLabel("Back one picture")
                               Button { video.togglePlay() } label: { Image(systemName: video.playing ? "pause.fill" : "play.fill").frame(width: 24) }
                                   .help("Play or pause (Space)").accessibilityLabel(video.playing ? "Pause" : "Play")
                               Button { video.step(1) } label: { Image(systemName: "forward.frame") }
                                   .help("Forward 1 picture (right arrow)").accessibilityLabel("Forward one picture")
                               Button { video.step(10) } label: { Image(systemName: "goforward.10") }
                                   .help("Forward 10 pictures (Shift-right arrow)").accessibilityLabel("Forward ten pictures")
                               Toggle("Mute", isOn: $video.muted).toggleStyle(.checkbox).fixedSize()
                                   .help("Takes effect the next time you press Play")
                           })
        } else {
            PlayerActionRows(setting: setting, using: using)
        }
    }
}

private struct SoundPart: View {
    let player: ChapterPlayerModel
    @ObservedObject var sound: SoundModel
    let marks: [Int64]
    var focus: FocusState<Bool>.Binding
    let setting: AnyView
    let using: AnyView

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ZStack {
                RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.15))
                if sound.timeline != nil {
                    VStack(spacing: 4) {
                        Image(systemName: "waveform").font(.largeTitle).foregroundStyle(.secondary).accessibilityHidden(true)
                        Text(SoundTimeline.label(sound.positionMs, places: player.places)).font(.title2.monospacedDigit())
                    }
                }
                if !sound.problem.isEmpty {
                    Text(sound.timeline == nil
                         ? "This file cannot be previewed here (\(sound.problem)) You can still type the chapter times."
                         : sound.problem)
                        .padding()
                }
            }
            .frame(maxWidth: .infinity, minHeight: 90, maxHeight: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { focus.wrappedValue = true }
            .accessibilityLabel("Sound position")
            if let timeline = sound.timeline {
                MarkedSlider(value: Binding(get: { Double(sound.positionMs) }, set: { sound.seek(Int($0.rounded())) }),
                             range: 0...Double(max(timeline.lengthMs, 1)),
                             fractions: marks.map { player.fraction(ofNanoseconds: $0) },
                             label: "Position in the file",
                             valueText: SoundTimeline.label(sound.positionMs, places: player.places))
                PlayerControls(setting: setting, using: using,
                               position: Text("\(SoundTimeline.label(sound.positionMs, places: player.places)) of \(SoundTimeline.label(timeline.lengthMs, places: player.places))").monospacedDigit(),
                               transport: Group {
                                   Button { sound.step(-1000) } label: { Image(systemName: "gobackward") }
                                       .help("Back 1 second (Option-Shift-left arrow)").accessibilityLabel("Back one second")
                                   Button { sound.step(-1) } label: { Image(systemName: "backward.frame") }
                                       .help("Back 1 millisecond (left arrow)").accessibilityLabel("Back one millisecond")
                                   Button { sound.togglePlay() } label: { Image(systemName: sound.playing ? "pause.fill" : "play.fill").frame(width: 24) }
                                       .help("Play or pause (Space)").accessibilityLabel(sound.playing ? "Pause" : "Play")
                                   Button { sound.step(1) } label: { Image(systemName: "forward.frame") }
                                       .help("Forward 1 millisecond (right arrow)").accessibilityLabel("Forward one millisecond")
                                   Button { sound.step(1000) } label: { Image(systemName: "goforward") }
                                       .help("Forward 1 second (Option-Shift-right arrow)").accessibilityLabel("Forward one second")
                                   Toggle("Mute", isOn: $sound.muted).toggleStyle(.checkbox).fixedSize()
                                       .help("Takes effect the next time you press Play")
                               })
            } else {
                PlayerActionRows(setting: setting, using: using)
            }
        }
    }
}
