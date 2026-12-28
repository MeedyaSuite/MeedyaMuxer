// The "Black Bars in This Video" sheet: finds the stretches of a video that sit in black bars, shows each one before and after,
// and saves the ticked ones as notes in the .meedyameta file (#618, D-133, D-461, D-464).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What this file is for: the person presses Find Black Bars… on the Properties tab. The helper reads the picture of the whole
// video once (`--find-black-bars`), measures every stretch of 2 seconds or more at full size, and the sheet lists them with the
// picture before and after the bars are taken off. Nothing is saved unless the person ticks a stretch and presses Save Ticked
// Stretches (D-133: never automatic, always a before and after view). Saving (`--save-black-bars`) writes confirmed notes into the
// readable shared section of the file's .meedyameta entry (D-461); the video file itself is never changed.
//
// How it fits the project: the looking and the saving are done by the Python helper (letterbox.py), so the app and the helper
// cannot disagree. The helper runs through `ChapterWorker`, the same tracked-process mechanism the chapter sheets use, so Stop,
// Cancel, Escape and quitting end it. The progress words come from `SuggestRules.status`, as in the Suggest Chapters sheet.
// The app makes no network request here: everything runs on this Mac.

// SwiftUI draws the sheet and supplies ObservableObject; AppKit gives NSImage for the pictures.
import SwiftUI

// MARK: - Job and reply types (plain values, no window needed)

/// `--find-black-bars`: read the video once and measure its black-bar stretches.
struct BlackBarsFindJob: Encodable {
    // The media file.
    var source: String
    // The folder that holds stored picture readings (shared with Suggest Chapters; the system may clear it).
    var cache: String
    // The folder the before and after pictures are stored in; the sheet makes it and deletes it on close.
    var pictureFolder: String
}

/// The four bars of a stretch, in the video's stored pixels (the number of pixels that would be taken off each side).
struct BlackBarsSides: Codable, Equatable {
    // Pixels at the left edge.
    var left: Int
    // Pixels at the top edge.
    var top: Int
    // Pixels at the right edge.
    var right: Int
    // Pixels at the bottom edge.
    var bottom: Int
}

/// A picture the helper stored in the picture folder: its file name is `<sha256>.jpg` (whatever the content), and it is shown with its size.
struct BlackBarsShot: Decodable, Equatable {
    // SHA-256 of the picture bytes in hex; also the file name stem.
    var sha256: String
    // Pixels across.
    var width: Int
    // Pixels down.
    var height: Int
}

/// One stretch of the video that sits in black bars, as `--find-black-bars` measured it.
struct BlackBarsStretch: Decodable, Identifiable, Equatable {
    // Start, in whole nanoseconds from the start of the file.
    var startNs: Int64
    // End, in whole nanoseconds from the start of the file.
    var endNs: Int64
    // The bars to take off, in stored pixels; sent back unchanged when the stretch is saved.
    var bars: BlackBarsSides
    // Whole per cent of the stretch's pictures that agree with these bars.
    var confidence: Int
    // The helper's own sentence, for example "Black bars found above and below (96 pixels each)."
    var text: String
    // The picture from the middle of the stretch, as it is.
    var before: BlackBarsShot
    // The same picture with the bars taken off.
    var after: BlackBarsShot
    // Stretches never overlap and each starts at its own time, so the start names the row.
    var id: Int64 { startNs }
}

/// The reply to `--find-black-bars`.
struct BlackBarsFindReply: Decodable, Equatable {
    // The stretches, earliest first.
    var runs: [BlackBarsStretch]
    // Plain sentences about the reading (for example a stretch that did not hold up); may be missing.
    var notes: [String]?
}

/// One ticked stretch as `--save-black-bars` wants it.
struct BlackBarsSaveRun: Encodable, Equatable {
    // Start, whole nanoseconds from the start of the file.
    var startNs: Int64
    // End, whole nanoseconds from the start of the file.
    var endNs: Int64
    // The bars, as found.
    var bars: BlackBarsSides
    // The per cent of pictures that agreed.
    var confidence: Int
}

/// `--save-black-bars`: write the ticked stretches as confirmed notes into the .meedyameta file. The video is not changed.
struct BlackBarsSaveJob: Encodable {
    // The media file.
    var source: String
    // The ticked stretches.
    var runs: [BlackBarsSaveRun]
}

/// The reply to `--save-black-bars`.
struct BlackBarsSaveReply: Decodable, Equatable {
    // How many stretches were saved.
    var saved: Int
    // The name of the .meedyameta file written.
    var file: String
}

// MARK: - The wording and the small rules

/// The words of the sheet and the rules that need no window, kept apart so a test can check them.
enum BlackBarsRules {
    /// Said when no stretch of 2 seconds or more was found.
    static let nothingFound = "No stretches with black bars of 2 seconds or more were found."

    /// "0:01:35" for a time in nanoseconds (hours, minutes, seconds; the time is rounded down to a whole second and never negative).
    /// - Parameter nanoseconds: the time from the start of the file.
    static func clock(_ nanoseconds: Int64) -> String {
        // Whole seconds, never below zero.
        let seconds = max(nanoseconds, 0) / 1_000_000_000
        // Hours, then two digits each for minutes and seconds.
        return String(format: "%lld:%02lld:%02lld", seconds / 3600, (seconds / 60) % 60, seconds % 60)
    }

    /// The line for a row: "0:00:00 to 0:01:35: Black bars found above and below (96 pixels each). 96% of pictures agree."
    /// - Parameter stretch: the stretch to describe.
    static func rowText(_ stretch: BlackBarsStretch) -> String {
        // The time span, the helper's sentence and how many pictures agreed.
        "\(clock(stretch.startNs)) to \(clock(stretch.endNs)): \(stretch.text) \(stretch.confidence)% of pictures agree."
    }

    /// The name of the .meedyameta file beside a media file: the name without its ending, plus ".meedyameta" (a first-character dot is not an ending).
    /// - Parameter fileName: the media file's name, for example "Film.mkv".
    static func sidecarName(for fileName: String) -> String {
        // The last dot, unless it is the first character.
        if let dot = fileName.lastIndex(of: "."), dot != fileName.startIndex { return String(fileName[..<dot]) + ".meedyameta" }
        // No ending to take off.
        return fileName + ".meedyameta"
    }

    /// The sentence under the list.
    /// - Parameter fileName: the media file's name.
    static func footnote(for fileName: String) -> String {
        "Saving notes these stretches in “\(sidecarName(for: fileName))” beside the video, so MeedyaSuite players can hide the bars. The video itself is not changed."
    }

    /// The sentence shown after a save.
    /// - Parameter file: the .meedyameta file's name the helper wrote.
    static func savedMessage(file: String) -> String { "Saved in “\(file)”. The video itself was not changed." }

    /// The stretches to save: the ticked ones, in order, as the helper wants them.
    /// - Parameters:
    ///   - stretches: every stretch found.
    ///   - ticked: the start times of the ticked ones.
    static func saveRuns(_ stretches: [BlackBarsStretch], ticked: Set<Int64>) -> [BlackBarsSaveRun] {
        // Only the ticked rows, earliest first.
        stretches.filter { ticked.contains($0.startNs) }.sorted { $0.startNs < $1.startNs }
            .map { BlackBarsSaveRun(startNs: $0.startNs, endNs: $0.endNs, bars: $0.bars, confidence: $0.confidence) }
    }

    /// The sentence a failure shows: the helper's own words, or a plain fallback when it said nothing.
    /// - Parameter error: what was thrown.
    static func failureText(_ error: Error) -> String {
        // The text of the error.
        let text = error.localizedDescription.trimmingCharacters(in: .whitespacesAndNewlines)
        // Never show an empty message.
        return text.isEmpty ? "The black bars of this video could not be found." : text
    }
}

// MARK: - The model

/// The state of the sheet: the reading, the list, the ticks and the save. `@MainActor` keeps everything on the main thread, which SwiftUI needs.
/// Side effects: starts the Python helper, keeps the Mac awake while the video is read (D-148), stops the helper on Stop, Cancel or close,
/// and makes a sheet-only folder for the before and after pictures that is deleted when the sheet closes.
@MainActor
final class BlackBarsInVideoModel: ObservableObject {
    /// Where the sheet is in its work.
    enum Phase: Equatable {
        // Reading the video.
        case finding
        // The list can be used (it may be empty).
        case ready
        // The ticked stretches are being saved.
        case saving
        // Saved: the plain sentence to show.
        case saved(String)
        // Nothing usable: the plain reason.
        case failed(String)
    }

    // The video being looked at, and the helper script.
    let source: URL
    let script: URL
    // Where the work is, how far it has got, and the words for it.
    @Published private(set) var phase = Phase.finding
    @Published private(set) var progress = 0.0
    @Published private(set) var step = ""
    // The stretches found, and any notes about the reading.
    @Published private(set) var stretches: [BlackBarsStretch] = []
    @Published private(set) var notes: [String] = []
    // The ticked stretches (by start time). The set starts empty: nothing is ticked for the person (D-133).
    @Published var ticked = Set<Int64>()
    // A plain message for the person after a refused save (the list stays so they can try again).
    @Published private(set) var message = ""

    // The time-left estimate for this reading; fresh each time the video is read.
    private var estimator = ProgressEstimator(now: ProcessInfo.processInfo.systemUptime)
    // Set by stop(): after it nothing more is started or shown.
    private var closed = false
    // Keeps the Mac awake while the video is read.
    private var awake: AwakeKeeper.Hold?
    // The folder for the before and after pictures: only this sheet uses it.
    let pictureFolder: URL

    /// Start for one video.
    /// - Parameters:
    ///   - source: the media file.
    ///   - script: the helper script inside the app.
    init(source: URL, script: URL) {
        self.source = source
        self.script = script
        // A folder only this sheet uses, deleted on close.
        pictureFolder = FileManager.default.temporaryDirectory.appendingPathComponent("BlackBarsInVideo-\(UUID().uuidString)", isDirectory: true)
    }

    /// True when at least one stretch is ticked and nothing is running: Save Ticked Stretches may be pressed.
    var canSave: Bool { phase == .ready && !ticked.isEmpty }

    /// Read the video and measure its stretches. Called once when the sheet opens.
    func start() async {
        // A second call, or one after closing, does nothing.
        guard phase == .finding, !closed else { return }
        // Keep the Mac awake while the video is read (D-148); the hold ends when this function does.
        awake = AwakeKeeper.shared.hold("looking for black bars")
        defer { awake = nil }
        do {
            // The folders the helper writes to.
            try? FileManager.default.createDirectory(at: SuggestChaptersModel.cacheFolder, withIntermediateDirectories: true)
            try FileManager.default.createDirectory(at: pictureFolder, withIntermediateDirectories: true)
            let job = BlackBarsFindJob(source: source.path, cache: SuggestChaptersModel.cacheFolder.path, pictureFolder: pictureFolder.path)
            let text = String(decoding: try JSONEncoder().encode(job), as: UTF8.self)
            // The helper's progress lines reach `absorb` on the main thread, a few times a second.
            let data = try await ChapterWorker.stream(script: script, mode: "--find-black-bars", argument: text, owner: self) { [weak self] batch in
                // The raw lines are read on the main actor, where the time estimate lives.
                let lines = (progress: batch.progress, step: batch.step)
                Task { @MainActor in self?.absorb(progress: lines.progress, step: lines.step) }
            }
            // Closed while reading: the answer is thrown away.
            guard !closed else { return }
            let answer = try JSONDecoder().decode(BlackBarsFindReply.self, from: data)
            stretches = answer.runs.sorted { $0.startNs < $1.startNs }
            notes = answer.notes ?? []
            phase = .ready
        } catch {
            // A closed sheet shows nothing more.
            guard !closed else { return }
            // A Stop with nothing read, or a failure: the plain reason.
            phase = .failed(BlackBarsRules.failureText(error))
        }
    }

    // Show the newest progress and step.
    private func absorb(progress line: String?, step stepLine: String?) {
        // Ignore a late line after the reading ended.
        guard phase == .finding else { return }
        // Plain words, percent and time left, worked out from the two raw lines (D-343).
        let read = SuggestRules.status(progress: line, step: stepLine, estimator: &estimator, now: ProcessInfo.processInfo.systemUptime, previous: step)
        if let fraction = read.fraction { progress = fraction }
        if !read.line.isEmpty { step = read.line }
    }

    /// Stop the reading that is running (the Stop button). The sheet then shows that it stopped.
    func stopFinding() { ChapterWorker.stop(owner: self) }

    /// Tick or untick a stretch.
    /// - Parameters:
    ///   - start: the stretch's start time.
    ///   - on: true to tick.
    func setTicked(_ start: Int64, _ on: Bool) { if on { ticked.insert(start) } else { ticked.remove(start) } }

    /// Save the ticked stretches as notes in the .meedyameta file. This is the ONLY place the sheet writes anything (D-133).
    /// A refusal (for example a file made by a newer version of the app) shows its own sentence and leaves the list as it is.
    func save() async {
        // Only with something ticked and nothing running.
        guard canSave else { return }
        message = ""
        phase = .saving
        do {
            let job = BlackBarsSaveJob(source: source.path, runs: BlackBarsRules.saveRuns(stretches, ticked: ticked))
            let done = try await ChapterWorker.call(BlackBarsSaveReply.self, script: script, mode: "--save-black-bars", job: job, owner: self)
            guard !closed else { return }
            phase = .saved(BlackBarsRules.savedMessage(file: done.file))
        } catch {
            guard !closed else { return }
            // Back to the list, with the refusal's own sentence above the buttons.
            message = BlackBarsRules.failureText(error)
            phase = .ready
        }
    }

    /// Stop everything this sheet started and delete its picture folder (Keep as It Is, Done, Cancel, Escape and a save all end here).
    func stop() {
        closed = true
        ChapterWorker.stop(owner: self)
        try? FileManager.default.removeItem(at: pictureFolder)
    }
}

// MARK: - Opening the sheet

/// A request to open the sheet for one video. `Identifiable` lets SwiftUI show it as a sheet that is presented for an item.
struct BlackBarsInVideoOpening: Identifiable {
    // A fresh id for each request so SwiftUI treats each as a new sheet.
    let id = UUID()
    // The video to look at.
    var source: URL
}

// MARK: - The sheet

/// The sheet. While the video is read it shows progress and Stop; then the stretches, each with its before and after pictures and a
/// tick box that starts unticked. Keep as It Is is the default button (Return); only Save Ticked Stretches writes.
struct BlackBarsInVideoSheet: View {
    // The sheet's own state.
    @StateObject private var model: BlackBarsInVideoModel
    // Closes the sheet.
    let close: () -> Void

    /// Build the sheet for one video.
    /// - Parameters:
    ///   - source: the video.
    ///   - script: the helper script inside the app.
    ///   - close: called to dismiss the sheet.
    init(source: URL, script: URL, close: @escaping () -> Void) {
        // Create the model once with StateObject(wrappedValue:).
        _model = StateObject(wrappedValue: BlackBarsInVideoModel(source: source, script: script))
        self.close = close
    }

    /// Stops the helper, deletes the pictures and closes. Nothing is saved.
    private func finish() {
        model.stop()
        close()
    }

    /// One picture with its title and size, drawn in a box of flexible size so the picture's own size never decides the sheet's.
    /// - Parameters:
    ///   - title: "Before" or "After".
    ///   - shot: the picture.
    private func panel(_ title: String, _ shot: BlackBarsShot) -> some View {
        VStack(spacing: 4) {
            Text(title).font(.subheadline.bold())
            // The picture is stored under its digest; the same loader the chapter sheets use.
            if let image = ChapterThumbnails.image(folder: model.pictureFolder, picture: ChapterPicture(sha256: shot.sha256, width: shot.width, height: shot.height, bytes: 0, origin: "frame", label: "")) {
                // An invisible box of flexible width and a height of at least 110 points, with the picture fitted over it.
                Color.clear
                    .frame(minWidth: 1, maxWidth: .infinity, minHeight: 110, idealHeight: 110, maxHeight: 160)
                    .overlay(Image(nsImage: image).resizable().scaledToFit().border(Color.secondary.opacity(0.4)))
                    // Spoken for VoiceOver.
                    .accessibilityLabel("\(title) picture, \(shot.width) by \(shot.height) pixels")
            } else {
                Text("This picture cannot be shown.").foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 110)
            }
            // The size in pixels (the sign is a multiplication sign).
            Text("\(shot.width) × \(shot.height) pixels").font(.caption).foregroundStyle(.secondary)
        }
    }

    /// One row: the tick box and the sentence, then the pictures before and after.
    /// - Parameter stretch: the stretch to show.
    private func row(_ stretch: BlackBarsStretch) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            // The sentence says what the stretch is; the tick box is a separate, labelled control so VoiceOver reads both.
            Text(BlackBarsRules.rowText(stretch)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            HStack(alignment: .top, spacing: 16) {
                panel("Before", stretch.before)
                panel("After", stretch.after)
            }
            // Starts unticked: the person decides (D-133).
            Toggle("Save this stretch", isOn: Binding(get: { model.ticked.contains(stretch.startNs) }, set: { model.setTicked(stretch.startNs, $0) }))
                .toggleStyle(.checkbox)
                .help("Note this stretch in the .meedyameta file. Nothing is saved until you press Save Ticked Stretches.")
        }
        .padding(.vertical, 6)
        // One group for VoiceOver, so the tick box is read with its stretch.
        .accessibilityElement(children: .contain)
    }

    /// The part between the title and the buttons, by phase.
    @ViewBuilder private var content: some View {
        switch model.phase {
        case .finding:
            // Progress and a way to stop.
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    ProgressView(value: model.progress > 0 ? model.progress : nil).frame(maxWidth: 260)
                        .accessibilityLabel("Looking for black bars")
                    Button("Stop") { model.stopFinding() }.help("Stop reading the video. Nothing is saved.")
                }
                Text(model.step.isEmpty ? "Looking through the video for black bars…" : model.step).foregroundStyle(.secondary)
                Text("This reads the whole video once, so a long film takes a while. Nothing is saved or changed.").font(.callout).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case .failed(let reason):
            // The helper's own sentence, selectable.
            Text(reason).textSelection(.enabled).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
        case .saved(let sentence):
            Text(sentence).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        case .ready, .saving:
            if model.stretches.isEmpty {
                // Nothing to review.
                VStack(alignment: .leading, spacing: 6) {
                    Text(BlackBarsRules.nothingFound)
                    ForEach(model.notes, id: \.self) { Text($0).font(.callout).foregroundStyle(.secondary) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Nothing is saved unless you tick a stretch and press Save Ticked Stretches.").font(.callout).foregroundStyle(.secondary)
                    ScrollView {
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(model.stretches) { stretch in
                                row(stretch)
                                Divider()
                            }
                        }
                        .padding(.trailing, 8)
                    }
                    .frame(maxHeight: .infinity)
                    Text(BlackBarsRules.footnote(for: model.source.lastPathComponent)).font(.callout).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    ForEach(model.notes, id: \.self) { Text($0).font(.callout).foregroundStyle(.secondary) }
                }
            }
        }
    }

    /// True when the sheet is showing the list (so the two choices are offered), and false for progress, a failure or a saved note (Done).
    private var choosing: Bool {
        // Only a ready or saving list with stretches offers the choice.
        (model.phase == .ready || model.phase == .saving) && !model.stretches.isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Black Bars in This Video").font(.title3.bold())
            Text(model.source.lastPathComponent).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            content.frame(maxHeight: .infinity, alignment: .top)
            // A refused save: the refusal's own sentence.
            if !model.message.isEmpty { Text(model.message).foregroundStyle(.red).textSelection(.enabled).fixedSize(horizontal: false, vertical: true) }
            Divider()
            HStack {
                Spacer()
                if choosing {
                    // Writes only the ticked stretches; greyed out until one is ticked.
                    Button("Save Ticked Stretches") { Task { await model.save() } }.disabled(!model.canSave)
                    // Keep as It Is is the default button (Return) and Escape too: it saves nothing; it waits while a save is running.
                    Button("Keep as It Is", action: finish).keyboardShortcut(.defaultAction).disabled(model.phase == .saving)
                } else if model.phase == .finding {
                    // While reading, closing is the same as stopping.
                    Button("Cancel", action: finish).keyboardShortcut(.cancelAction)
                } else {
                    // Nothing found, a failure, or saved.
                    Button("Done", action: finish).keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20)
        // The Escape key closes a sheet by itself; the close ends here too (onDisappear below), so nothing is saved and nothing keeps running.
        // Escape and a click outside do nothing while a save is running, so a save is never cut short by closing the sheet (#620).
        .interactiveDismissDisabled(model.phase == .saving)
        // Resizable (D-136); the list takes the spare room.
        .resizableSheet(minWidth: 640, minHeight: 480, autosaveName: "blackBarsInVideo")
        // Reads the video when the sheet opens; the task ends when the sheet closes.
        .task { await model.start() }
        // The picture folder is removed even when the sheet is closed in a way that skips the buttons.
        .onDisappear { model.stop() }
    }
}
