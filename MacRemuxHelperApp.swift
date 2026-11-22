import AppKit
import SwiftUI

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
            Toggle("Rename audio tracks", isOn: $audio)
            Toggle("Rename subtitle and caption tracks", isOn: $subtitle)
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
    let cea: Bool
    let aac: Bool
    let audio_changes: Bool
    let titles: [String]
    let package: Bool
    let overwrite: Bool
    let lookup: Bool
    let trickplay: Bool
    let catalog_artwork: Bool
}

@MainActor
final class Workflow: ObservableObject {
    static let shared = Workflow()

    @Published private(set) var running = false
    @Published private(set) var inspecting = false
    @Published private(set) var inspectionFailures: [URL] = []
    @Published private(set) var status = "Add MKV or MP4 files to begin."
    @Published private(set) var transcript = ""
    @Published private(set) var sources: [URL] = []
    @Published private(set) var mediaTypes: Set<String> = []
    @Published private(set) var progressValue = 0.0
    @Published private(set) var outputFolder: URL?
    @Published var format = "MP4"
    @Published var includeSubtitles = true
    @Published var cea = false
    @Published var aac = false
    @Published var audioChanges = false
    @Published var package = false
    @Published var overwrite = false
    @Published var lookup = false
    @Published var trickplay = false
    @Published var catalogArtwork = false
    var hasSameFormat: Bool { sources.contains { $0.pathExtension.lowercased() == format.lowercased() } }
    @Published var renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
    @Published var renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
    @Published var renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)

    private func selectMedia(multiple: Bool) -> [URL] {
        let picker = NSOpenPanel()
        picker.title = "Choose MKV or MP4 files"
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = multiple
        guard picker.runModal() == .OK else { return [] }
        return picker.urls.filter { ["mkv", "mp4"].contains($0.pathExtension.lowercased()) }
    }

    func addFiles() {
        let added = selectMedia(multiple: true).filter { !sources.contains($0) }
        guard !added.isEmpty else { return }
        if sources.isEmpty {
            renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
            renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
            renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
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
            let (types, failures) = await Task.detached {
                var found: Set<String> = []
                var failures: [(URL, String)] = []
                for url in files {
                    let worker = Process()
                    let pipe = Pipe()
                    worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                    worker.arguments = ["-B", script.path, "--inspect", url.path]
                    worker.standardOutput = pipe
                    worker.standardError = pipe
                    do {
                        try worker.run()
                        try? pipe.fileHandleForWriting.close()
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        worker.waitUntilExit()
                        if worker.terminationStatus == 0,
                           let result = try? JSONDecoder().decode([String].self, from: data), !result.isEmpty {
                            found.formUnion(result)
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
            mediaTypes.formUnion(types)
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
        mediaTypes.removeAll()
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
        let titles = [(renameVideo, "video"), (renameAudio, "audio"), (renameSubtitles, "subtitle")]
            .compactMap { $0.0 ? $0.1 : nil }
        var used: Set<String> = []
        let jobs: [([String], String)] = sources.compactMap { source in
            let stem = source.deletingPathExtension().lastPathComponent
            let ext = format.lowercased()
            var sequence = 1
            let base = source.pathExtension.lowercased() == ext ? "\(stem) - remux" : stem
            var filename = "\(base).\(ext)"
            while used.contains(filename.lowercased()) {
                sequence += 1
                filename = "\(base) \(sequence).\(ext)"
            }
            used.insert(filename.lowercased())
            let job = RemuxJob(source: source.path, destination: folder.appendingPathComponent(filename).path,
                               subtitles: includeSubtitles, cea: cea, aac: aac && mediaTypes.contains("audio"),
                               audio_changes: audioChanges, titles: titles, package: package,
                               overwrite: overwrite, lookup: lookup, trickplay: trickplay, catalog_artwork: catalogArtwork)
            guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else {
                return nil
            }
            return (["--job", json], source.lastPathComponent)
        }
        runJobs(jobs, batch: true)
    }

    private func runJobs(_ jobs: [([String], String)], batch: Bool) {
        guard !running, !jobs.isEmpty, let script = engine else { return }
        running = true
        transcript = ""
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
                (batch ? "Finished \(jobs.count) jobs." : "Ready for another file.")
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

@main
struct MacRemuxHelperApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var workflow = Workflow.shared

    var body: some Scene {
        Window(appTitle, id: "main") {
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

                if !workflow.sources.isEmpty {
                    List(workflow.sources, id: \.self) { Text($0.lastPathComponent) }
                        .frame(minHeight: 70, maxHeight: 150)

                    Form {
                        Picker("Container", selection: $workflow.format) {
                            Text("MP4").tag("MP4")
                            Text("MKV").tag("MKV")
                        }.pickerStyle(.segmented)
                        Toggle("Rename Video Tracks", isOn: $workflow.renameVideo)
                            .disabled(!workflow.mediaTypes.contains("video"))
                        Toggle("Rename Audio Tracks", isOn: $workflow.renameAudio)
                            .disabled(!workflow.mediaTypes.contains("audio"))
                        Toggle("Rename Subtitle and Caption Tracks", isOn: $workflow.renameSubtitles)
                            .disabled(!workflow.includeSubtitles || !workflow.mediaTypes.contains("subtitle"))
                        Toggle("Keep Subtitles and Captions", isOn: $workflow.includeSubtitles)
                            .disabled(!workflow.mediaTypes.contains("subtitle"))
                        Toggle("Add CEA-608 and CEA-708", isOn: $workflow.cea)
                            .disabled(workflow.format != "MP4" || !workflow.includeSubtitles || !workflow.mediaTypes.contains("subtitle"))
                        Toggle("Add AAC Companions When Needed", isOn: $workflow.aac)
                            .disabled(!workflow.mediaTypes.contains("audio"))
                        Toggle("Allow AAC Parameter Changes", isOn: $workflow.audioChanges)
                            .disabled(!workflow.aac || !workflow.mediaTypes.contains("audio"))
                        Toggle("Replace Same-Format Sources (Move Originals to Trash)", isOn: $workflow.overwrite)
                            .disabled(!workflow.hasSameFormat)
                        Toggle("Save Tagged Media and Sidecars", isOn: $workflow.package)
                            .disabled(workflow.format != "MP4")
                        Toggle("Look Up Catalog Metadata", isOn: $workflow.lookup)
                            .disabled(workflow.format != "MP4" || !workflow.package)
                        Toggle("Download Catalog Artwork", isOn: $workflow.catalogArtwork)
                            .disabled(workflow.format != "MP4" || !workflow.package || !workflow.lookup)
                        Toggle("Generate Jellyfin Trickplay", isOn: $workflow.trickplay)
                            .disabled(workflow.format != "MP4" || !workflow.package)
                    }
                    .disabled(workflow.running || workflow.inspecting)
                }

                HStack {
                    Text(workflow.inspecting ? "Inspecting files…" : workflow.status)
                    if !workflow.inspectionFailures.isEmpty {
                        Button("Retry Inspection", action: workflow.retryInspection)
                            .disabled(workflow.inspecting || workflow.running)
                    }
                    Spacer()
                    Button("Open Output Folder", action: workflow.openOutput)
                        .disabled(workflow.outputFolder == nil || workflow.running)
                    Button("Remux", action: workflow.start)
                        .keyboardShortcut(.defaultAction)
                        .disabled(workflow.sources.isEmpty || workflow.running || workflow.inspecting || !workflow.inspectionFailures.isEmpty)
                }
                if workflow.running || workflow.progressValue > 0 {
                    ProgressView(value: workflow.progressValue)
                }
                if !workflow.transcript.isEmpty {
                    ScrollView {
                        Text(workflow.transcript)
                            .font(.system(.caption, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(minHeight: 120)
                }
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .padding(24)
          }
          .frame(minWidth: 600, minHeight: 280, maxHeight: .infinity, alignment: .topLeading)
        }
        .defaultSize(width: 700, height: 620)
        Settings { TrackTitleSettings() }
    }
}
