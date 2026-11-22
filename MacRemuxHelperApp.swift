import AppKit
import SwiftUI
import UniformTypeIdentifiers

private enum TrackTitleDefaults {
    static let video = "renameVideoTitles"
    static let audio = "renameAudioTitles"
    static let subtitle = "renameSubtitleTitles"

    static var selected: String {
        [(video, "video"), (audio, "audio"), (subtitle, "subtitle")]
            .filter { UserDefaults.standard.bool(forKey: $0.0) }
            .map { $0.1 }
            .joined(separator: ",")
    }
}

private struct TrackTitleSettings: View {
    @AppStorage(TrackTitleDefaults.video) private var video = false
    @AppStorage(TrackTitleDefaults.audio) private var audio = false
    @AppStorage(TrackTitleDefaults.subtitle) private var subtitle = false

    var body: some View {
        Form {
            Toggle("Rename video tracks", isOn: $video)
                .help("Use resolution and detected HDR formats for video titles.")
            Toggle("Rename audio tracks", isOn: $audio)
                .help("Name main audio tracks by language, codec and channel layout. Keep contextual secondary titles.")
            Toggle("Rename subtitle and caption tracks", isOn: $subtitle)
                .help("Name subtitles and captions by language and role, including SDH.")
            Text("These defaults apply to new queues and custom advanced remuxes. Saved presets use their own choices.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(width: 420)
    }
}

private let appTitle = "Meedya Remux Helper for Mac"

private struct RemuxJob: Encodable {
    let source: String
    let destination: String
    let subtitles: Bool
    let cea_formats: [Int]
    let aac: Bool
    let lossless: Bool
    let audio_changes: Bool
    let titles: [String]
    let package: Bool
    let overwrite: Bool
    let lookup: Bool
    let trickplay: Bool
    let catalog_artwork: Bool
}

private struct QueueOptions {
    var format = "MP4"
    var includeSubtitles = true
    var cea608 = false
    var cea708 = false
    var aac = true {
        didSet {
            if aac && !oldValue { audioChanges = true }
        }
    }
    var lossless = false
    var audioChanges = true
    var package = true
    var overwrite = true
    var lookup = true
    var trickplay = true
    var catalogArtwork = true
    var renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
    var renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
    var renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)

    var losslessCodec: String { format == "MP4" ? "ALAC" : "FLAC" }
}

private struct QueueInspection: Decodable {
    let capabilities: Set<String>
    let mp4Errors: [String: String]
    let mkvError: String?
    let container: String
    let tracks: [String]

    func blocker(for options: QueueOptions) -> String? {
        options.format == "MP4" ? mp4Errors[options.includeSubtitles ? "keep" : "omit"] : mkvError
    }
}

private struct QueueOptionControls: View {
    @Binding var options: QueueOptions
    let mediaTypes: Set<String>
    let sameFormat: Bool

    var body: some View {
        Form {
            Picker("Container", selection: $options.format) {
                Text("MP4").tag("MP4")
                Text("MKV").tag("MKV")
            }.pickerStyle(.segmented)
                .help("Choose the output container.")
            Toggle("Rename Video Tracks", isOn: $options.renameVideo)
                .help("Use resolution and detected HDR formats for video titles.")
                .disabled(!mediaTypes.contains("video"))
            Toggle("Rename Audio Tracks", isOn: $options.renameAudio)
                .help("Name main audio tracks by language, codec and layout. Keep contextual secondary titles.")
                .disabled(!mediaTypes.contains("audio"))
            Toggle("Rename Subtitle and Caption Tracks", isOn: $options.renameSubtitles)
                .help("Name subtitles and captions by language and role, including SDH.")
                .disabled(!options.includeSubtitles || !mediaTypes.contains("subtitle"))
            Toggle("Keep Subtitles and Captions", isOn: $options.includeSubtitles)
                .help("Copy supported tracks, convert text for MP4 and retain bitmap sidecars.")
                .disabled(!mediaTypes.contains("subtitle"))
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Add CEA-608", isOn: $options.cea608)
                Toggle("Add CEA-708", isOn: $options.cea708)
            }
            .padding(.leading, 20)
            .help("Encode the selected closed-caption formats from available MP4 timed text. Requires GStreamer.")
            .disabled(options.format != "MP4" || !options.includeSubtitles || !mediaTypes.contains("cea-source"))
            Toggle("Add AAC Companions When Needed", isOn: $options.aac)
                .help("Add playback-compatible AAC when no likely equivalent exists. Keeps original audio.")
                .disabled(!mediaTypes.contains("audio"))
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Allow AAC Parameter Changes", isOn: $options.audioChanges)
                    .help("Allow lower sample rate, reduced encoder input precision, speaker relabelling or a downmix.")
                    .disabled(!options.aac || !mediaTypes.contains("audio"))
                Text("If AAC needs a lower sample rate, lower input precision, or different speaker channels, allow the companion anyway. If off, skip that companion. The original audio is kept either way.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.leading, 20)
            Toggle("Add Lossless Companions (\(options.losslessCodec))", isOn: $options.lossless)
                .help("Add ALAC for MP4 or FLAC for MKV without changing source sample rate, depth or speaker layout.")
                .disabled(!mediaTypes.contains("companion-" + options.losslessCodec.lowercased()))
            Toggle("Replace Same-Format Sources (Move Originals to Trash)", isOn: $options.overwrite)
                .help("Verify same-container output before moving the original to Trash and saving under the original name.")
                .disabled(!sameFormat)
            Toggle("Save Tagged Media and Sidecars", isOn: $options.package)
                .help("Embed metadata and save library files beside the MP4.")
                .disabled(options.format != "MP4")
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Look Up Catalog Metadata", isOn: $options.lookup)
                    .help("Search a provider and review its matches before applying one.")
                Toggle("Download Catalog Artwork", isOn: $options.catalogArtwork)
                    .help("Download available artwork from the selected catalog match.")
                    .disabled(!options.lookup)
                Toggle("Generate Jellyfin Trickplay", isOn: $options.trickplay)
                    .help("Create image previews for seeking in Jellyfin when the source supports it.")
            }
            .padding(.leading, 20)
            .disabled(options.format != "MP4" || !options.package)
        }
    }
}

@MainActor
final class Workflow: ObservableObject {
    static let shared = Workflow()

    @Published private(set) var running = false
    @Published private(set) var inspecting = false
    @Published var dropTargeted = false
    private var loadingDrop = false
    @Published private(set) var inspectionFailures: [URL] = []
    @Published private(set) var status = "Add MKV or MP4 files to begin."
    @Published private(set) var transcript = ""
    @Published var followLog = true
    @Published private(set) var sources: [URL] = []
    @Published private(set) fileprivate var inspections: [URL: QueueInspection] = [:]
    @Published private(set) var progressValue = 0.0
    @Published private(set) var outputFolder: URL?
    @Published fileprivate var options = QueueOptions()
    @Published fileprivate var overrides: [URL: QueueOptions] = [:]

    @Published fileprivate var editor: QueueEditorSelection?
    @Published fileprivate var draft = QueueOptions()

    var mediaTypes: Set<String> {
        Set(inspections.values.flatMap(\.capabilities))
    }
    var hasSameFormat: Bool { inspections.values.contains { $0.container == options.format } }
    var runnable: [URL] {
        sources.filter { source in
            guard let inspection = inspections[source] else { return false }
            return inspection.blocker(for: overrides[source] ?? options) == nil
        }
    }

    func queueSummary(for source: URL) -> String {
        guard let info = inspections[source] else {
            return inspectionFailures.contains(source) ? "Inspection failed" : "Inspecting…"
        }
        let selected = overrides[source] ?? options
        if let blocker = info.blocker(for: selected) { return blocker }
        var choices = [selected.format]
        if overrides[source] != nil { choices.append("Custom options") }
        if selected.includeSubtitles && info.capabilities.contains("subtitle") {
            choices.append("Keep subtitles")
            if selected.format == "MP4" && info.capabilities.contains("cea-source") {
                if selected.cea608 { choices.append("CEA-608") }
                if selected.cea708 { choices.append("CEA-708") }
            }
        }
        if selected.aac && info.capabilities.contains("audio") { choices.append("AAC if needed") }
        if selected.lossless && info.capabilities.contains("companion-" + selected.losslessCodec.lowercased()) {
            choices.append(selected.losslessCodec + " if needed")
        }
        if selected.overwrite && info.container == selected.format { choices.append("Original to Trash") }
        if selected.package && selected.format == "MP4" {
            choices.append("Tags and sidecars")
            if selected.lookup { choices.append("Catalog lookup") }
            if selected.trickplay { choices.append("Trickplay if supported") }
        }
        return choices.joined(separator: " · ")
    }

    private func selectMedia(multiple: Bool) -> [URL] {
        let picker = NSOpenPanel()
        picker.title = "Choose MKV or MP4 files"
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = multiple
        let defaults = UserDefaults.standard
        let key = "lastMediaDirectory"
        if let path = defaults.string(forKey: key),
           (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            picker.directoryURL = URL(fileURLWithPath: path, isDirectory: true)
        }
        guard picker.runModal() == .OK else { return [] }
        let files = picker.urls.filter { ["mkv", "mp4"].contains($0.pathExtension.lowercased()) }
        if let last = files.last {
            defaults.set(last.deletingLastPathComponent().path, forKey: key)
        }
        return files
    }

    func addFiles() {
        guard !loadingDrop else { return }
        enqueue(selectMedia(multiple: true))
    }

    func dropFiles(_ providers: [NSItemProvider]) -> Bool {
        guard !running, !inspecting, !loadingDrop else { return false }
        let fileProviders = providers.filter { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }
        guard !fileProviders.isEmpty else { return false }
        loadingDrop = true
        let group = DispatchGroup()
        var files: [Int: URL] = [:]
        for (index, provider) in fileProviders.enumerated() {
            group.enter()
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                let url = (item as? URL)
                    ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                DispatchQueue.main.async {
                    if let url { files[index] = url }
                    group.leave()
                }
            }
        }
        group.notify(queue: .main) {
            self.loadingDrop = false
            self.enqueue(files.keys.sorted().compactMap { files[$0] }, fromDrop: true)
        }
        return true
    }

    private func enqueue(_ files: [URL], fromDrop: Bool = false) {
        guard !running, !inspecting else { return }
        let supported = files.filter {
            $0.isFileURL && ["mkv", "mp4"].contains($0.pathExtension.lowercased()) &&
                (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) != true
        }
        var queued = Set(sources.map { $0.standardizedFileURL })
        let added = supported.filter { queued.insert($0.standardizedFileURL).inserted }
        if fromDrop, let last = added.last {
            UserDefaults.standard.set(last.deletingLastPathComponent().path, forKey: "lastMediaDirectory")
        }
        if fromDrop && supported.isEmpty {
            status = "Drop MKV or MP4 files to add them."
        }
        guard !added.isEmpty else { return }
        if sources.isEmpty {
            options.renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
            options.renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
            options.renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
        }
        sources.append(contentsOf: added)
        inspect(added)
    }

    func retryInspection() {
        inspect(inspectionFailures)
    }

    private func inspect(_ files: [URL]) {
        guard let script = engine else {
            inspectionFailures.append(contentsOf: files.filter { !inspectionFailures.contains($0) })
            status = "The app bundle is missing its remux engine."
            return
        }
        inspecting = true
        inspectionFailures.removeAll { files.contains($0) }
        Task {
            let (results, failures) = await Task.detached {
                var found: [URL: QueueInspection] = [:]
                var failures: [(URL, String)] = []
                for url in files {
                    let worker = Process()
                    let pipe = Pipe()
                    worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                    worker.arguments = ["-B", script.path, "--queue-inspect", url.path]
                    worker.standardOutput = pipe
                    worker.standardError = pipe
                    do {
                        try worker.run()
                        try? pipe.fileHandleForWriting.close()
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        worker.waitUntilExit()
                        if worker.terminationStatus == 0,
                           let result = try? JSONDecoder().decode(QueueInspection.self, from: data), !result.capabilities.isEmpty {
                            found[url] = result
                        } else {
                            let detail = String(decoding: data, as: UTF8.self)
                                .trimmingCharacters(in: .whitespacesAndNewlines)
                            failures.append((url, detail.isEmpty ? "No track information returned." : detail))
                        }
                    } catch {
                        failures.append((url, error.localizedDescription))
                    }
                }
                return (found, failures)
            }.value
            inspections.merge(results) { _, latest in latest }
            for (url, detail) in failures {
                inspectionFailures.append(url)
                transcript.append("Could not inspect \(url.lastPathComponent):\n\(detail)\n")
            }
            inspecting = false
            status = inspectionFailures.isEmpty ? "Ready to remux." : "Could not inspect \(inspectionFailures.count) file(s)."
        }
    }

    func clear() {
        sources.removeAll()
        inspections.removeAll()
        overrides.removeAll()
        inspectionFailures.removeAll()
        transcript = ""
        status = "Add MKV or MP4 files to begin."
    }

    func openLogs() {
        let folder = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/MacRemuxHelper", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            NSWorkspace.shared.open(folder)
        } catch {
            status = error.localizedDescription
        }
    }

    func openOutput() {
        if let outputFolder { NSWorkspace.shared.open(outputFolder) }
    }

    private var engine: URL? {
        Bundle.main.url(forResource: "remux_helper", withExtension: "py")
    }

    func advanced() {
        let selected = sources.count == 1 ? sources : selectMedia(multiple: false)
        guard let source = selected.first else { return }
        runJobs([([source.path], source.lastPathComponent)], batch: false)
    }

    func start() {
        let picker = NSOpenPanel()
        picker.title = "Choose an output folder"
        picker.canChooseDirectories = true
        picker.canChooseFiles = false
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        outputFolder = folder
        let skipped = sources.filter { !runnable.contains($0) }
        let preflight = skipped.map { "Skipped \($0.lastPathComponent): \(queueSummary(for: $0))" }
        var used: Set<String> = []
        let jobs: [([String], String)] = runnable.compactMap { source in
            guard let info = inspections[source] else { return nil }
            let selected = overrides[source] ?? options
            let types = info.capabilities
            let titles = [(selected.renameVideo, "video"), (selected.renameAudio, "audio"),
                          (selected.renameSubtitles, "subtitle")]
                .compactMap { $0.0 && types.contains($0.1) ? $0.1 : nil }
            let cea = selected.format == "MP4" && selected.includeSubtitles && types.contains("cea-source")
                ? [(selected.cea608, 608), (selected.cea708, 708)].compactMap { $0.0 ? $0.1 : nil } : []
            let stem = source.deletingPathExtension().lastPathComponent
            let ext = selected.format.lowercased()
            var sequence = 1
            let base = source.pathExtension.lowercased() == ext ? "\(stem) - remux" : stem
            var filename = "\(base).\(ext)"
            while used.contains(filename.lowercased()) {
                sequence += 1
                filename = "\(base) \(sequence).\(ext)"
            }
            used.insert(filename.lowercased())
            let job = RemuxJob(source: source.path, destination: folder.appendingPathComponent(filename).path,
                               subtitles: selected.includeSubtitles, cea_formats: cea,
                               aac: selected.aac && types.contains("audio"),
                               lossless: selected.lossless && types.contains("companion-" + selected.losslessCodec.lowercased()),
                               audio_changes: selected.audioChanges, titles: titles, package: selected.package,
                               overwrite: selected.overwrite && info.container == selected.format,
                               lookup: selected.lookup, trickplay: selected.trickplay, catalog_artwork: selected.catalogArtwork)
            guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else {
                return nil
            }
            return (["--job", json], source.lastPathComponent)
        }
        runJobs(jobs, batch: true, preflight: preflight)
    }

    private func runJobs(_ jobs: [([String], String)], batch: Bool, preflight: [String] = []) {
        guard !running, !jobs.isEmpty, let script = engine else { return }
        running = true
        transcript = preflight.isEmpty ? "" : preflight.joined(separator: "\n") + "\n"
        progressValue = 0
        Task {
            var failures = 0
            for (index, job) in jobs.enumerated() {
                status = "\(index + 1) of \(jobs.count) · \(job.1)"
                let success = await run(script, arguments: job.0) { fraction in
                    self.progressValue = max(self.progressValue, (Double(index) + fraction) / Double(jobs.count))
                    NSApplication.shared.dockTile.badgeLabel = "\(Int(self.progressValue * 100))%"
                }
                if !success { failures += 1 }
                progressValue = Double(index + 1) / Double(jobs.count)
            }
            NSApplication.shared.dockTile.badgeLabel = nil
            status = failures > 0 ? "\(failures) of \(jobs.count) jobs failed. See the log." :
                (batch ? "Finished \(jobs.count) jobs.\(preflight.isEmpty ? "" : " Skipped \(preflight.count).")" : "Ready for another file.")
            running = false
        }
    }

    private func run(_ script: URL, arguments: [String], update: (Double) -> Void) async -> Bool {
        let worker = Process()
        let pipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-u", script.path] + arguments
        var environment = ProcessInfo.processInfo.environment
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        worker.environment = environment
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        worker.standardInput = FileHandle.nullDevice
        worker.standardOutput = pipe
        worker.standardError = pipe
        do {
            try worker.run()
            try? pipe.fileHandleForWriting.close()
            for try await line in pipe.fileHandleForReading.bytes.lines {
                if line.hasPrefix("MEEDYA_PROGRESS="), let fraction = Double(line.dropFirst(16)) {
                    update(fraction)
                } else {
                    transcript.append(line + "\n")
                    if transcript.count > 40_000 { transcript = String(transcript.suffix(32_000)) }
                }
            }
            worker.waitUntilExit()
            return worker.terminationStatus == 0
        } catch {
            transcript.append(error.localizedDescription + "\n")
            return false
        }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard Workflow.shared.running else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "A workflow is still open"
        alert.informativeText = "Finish the operation or cancel its current prompt before quitting."
        alert.runModal()
        return .terminateCancel
    }
}

private struct QueueFileEditor: View {
    let source: URL
    let inspection: QueueInspection
    @Binding var options: QueueOptions
    let apply: (QueueOptions?) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(source.lastPathComponent).font(.headline)
            Text(inspection.tracks.joined(separator: "\n")).font(.callout)
            if let blocker = inspection.blocker(for: options) {
                Text(blocker).foregroundStyle(.red)
            }
            ScrollView {
                QueueOptionControls(options: $options, mediaTypes: inspection.capabilities,
                                    sameFormat: inspection.container == options.format)
            }
            HStack {
                Button("Use Shared Options") { apply(nil); dismiss() }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Apply to File") { apply(options); dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 560, height: 590)
    }
}

private struct QueueEditorSelection: Identifiable {
    let source: URL
    var id: URL { source }
}

private struct RemuxLogPane: View {
    let transcript: String
    @Binding var follow: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Run Log").font(.headline)
                Spacer()
                Toggle("Follow Output", isOn: $follow).toggleStyle(.checkbox)
            }
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(transcript.isEmpty ? "Output will appear here when a remux starts." : transcript)
                            .font(.system(.caption, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Color.clear.frame(height: 1).id("log-end")
                    }
                }
                .onChange(of: transcript) { _ in
                    if follow { reader.scrollTo("log-end", anchor: .bottom) }
                }
                .onChange(of: follow) { enabled in
                    if enabled { reader.scrollTo("log-end", anchor: .bottom) }
                }
                .accessibilityLabel("Run log output")
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

@main
struct MacRemuxHelperApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var workflow = Workflow.shared

    private var queueStatus: some View {
        Text(workflow.inspecting ? "Inspecting files…" : workflow.status)
    }

    private var queueActions: some View {
        HStack {
            if !workflow.inspectionFailures.isEmpty {
                Button("Retry Inspection", action: workflow.retryInspection)
                    .disabled(workflow.inspecting || workflow.running)
            }
            Button("Open Output Folder", action: workflow.openOutput)
                .disabled(workflow.outputFolder == nil || workflow.running)
            Button("Remux", action: workflow.start)
                .keyboardShortcut(.defaultAction)
                .disabled(workflow.runnable.isEmpty || workflow.running || workflow.inspecting)
        }
    }

    var body: some Scene {
        Window(appTitle, id: "main") {
          VSplitView {
          ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Button("Add Files…", action: workflow.addFiles).keyboardShortcut("o")
                    Button("Clear", action: workflow.clear).disabled(workflow.sources.isEmpty)
                    Spacer()
                    Button("Advanced…", action: workflow.advanced)
                    Button("Open Logs", action: workflow.openLogs)
                }
                .disabled(workflow.running || workflow.inspecting)

                Label("Drop MKV or MP4 files here", systemImage: "arrow.down.to.line")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity)
                    .padding(10)
                    .background(workflow.dropTargeted ? Color.accentColor.opacity(0.15) : Color.clear)
                    .overlay {
                        RoundedRectangle(cornerRadius: 8)
                            .strokeBorder(workflow.dropTargeted ? Color.accentColor : Color.secondary.opacity(0.4),
                                          style: StrokeStyle(lineWidth: 1, dash: [4]))
                    }
                    .accessibilityHidden(workflow.running || workflow.inspecting)

                if !workflow.sources.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(workflow.sources, id: \.self) { source in
                            HStack(alignment: .top) {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(source.lastPathComponent).lineLimit(2)
                                    Text(workflow.queueSummary(for: source))
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button("Options…") {
                                    workflow.draft = workflow.overrides[source] ?? workflow.options
                                    workflow.editor = QueueEditorSelection(source: source)
                                }
                                    .disabled(workflow.inspections[source] == nil)
                            }
                        }
                    }
                    .disabled(workflow.running || workflow.inspecting)
                    QueueOptionControls(options: $workflow.options, mediaTypes: workflow.mediaTypes,
                                        sameFormat: workflow.hasSameFormat)
                    .disabled(workflow.running || workflow.inspecting)
                }

                ViewThatFits(in: .horizontal) {
                    HStack {
                        queueStatus.fixedSize(horizontal: true, vertical: false)
                        Spacer()
                        queueActions
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        queueStatus
                        queueActions
                    }
                }
                if workflow.running || workflow.progressValue > 0 {
                    ProgressView(value: workflow.progressValue)
                }
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .padding(24)
          }
          .frame(minHeight: 180, maxHeight: .infinity, alignment: .topLeading)
          RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
              .frame(minHeight: 120, idealHeight: 200)
          }
          .frame(minWidth: 460, minHeight: 340, alignment: .topLeading)
          .onDrop(of: [.fileURL], isTargeted: $workflow.dropTargeted, perform: workflow.dropFiles)
          .sheet(item: $workflow.editor) { selection in
              if let inspection = workflow.inspections[selection.source] {
                  QueueFileEditor(source: selection.source, inspection: inspection,
                                  options: $workflow.draft) {
                      workflow.overrides[selection.source] = $0
                  }
              }
          }
        }
        .defaultSize(width: 700, height: 620)
        Settings { TrackTitleSettings() }
    }
}
