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
            Text("These defaults preselect track types when customizing a remux. Saved presets use their own choices.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
        .padding(20)
        .frame(width: 420)
    }
}

@MainActor
final class Workflow: ObservableObject {
    static let shared = Workflow()

    @Published private(set) var running = false
    @Published private(set) var status = "Choose a media file to begin."
    @Published private(set) var transcript = ""

    func chooseFile() {
        let picker = NSOpenPanel()
        picker.title = "Choose an MKV or MP4"
        picker.canChooseFiles = true
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = false
        guard picker.runModal() == .OK, let url = picker.url else { return }
        guard ["mkv", "mp4"].contains(url.pathExtension.lowercased()) else {
            status = "Choose an MKV or MP4 file."
            return
        }
        start(url)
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

    private func start(_ source: URL) {
        guard !running, let script = Bundle.main.url(forResource: "remux_helper", withExtension: "py") else {
            status = "The app bundle is missing its remux engine."
            return
        }
        running = true
        status = source.lastPathComponent
        transcript = ""
        let worker = Process()
        let pipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-u", script.path, source.path]
        var environment = ProcessInfo.processInfo.environment
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        worker.environment = environment
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        worker.standardInput = FileHandle.nullDevice
        worker.standardOutput = pipe
        worker.standardError = pipe
        do {
            try worker.run()
        } catch {
            running = false
            status = "Could not start the remux engine."
            transcript = error.localizedDescription
            return
        }
        try? pipe.fileHandleForWriting.close()

        Task {
            do {
                for try await line in pipe.fileHandleForReading.bytes.lines {
                    transcript.append(line + "\n")
                    if transcript.count > 40_000 {
                        transcript = String(transcript.suffix(32_000))
                    }
                }
            } catch {
                transcript.append(error.localizedDescription)
            }
            // The output pipe reaches EOF as the engine exits.
            worker.waitUntilExit()
            status = worker.terminationStatus == 0 ? "Ready for another file." : "The operation failed. See the log."
            running = false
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
        Window("Meedya Remux Helper", id: "main") {
            VStack(alignment: .leading, spacing: 16) {
                Text("Meedya Remux Helper").font(.title2.bold())
                Text(workflow.status).lineLimit(2)
                HStack {
                    Button("Choose Media…", action: workflow.chooseFile)
                        .keyboardShortcut("o")
                        .disabled(workflow.running)
                    Button("Open Logs Folder", action: workflow.openLogs)
                    if workflow.running {
                        ProgressView().controlSize(.small).accessibilityLabel("Workflow in progress")
                    }
                }
                if !workflow.transcript.isEmpty {
                    ScrollView {
                        Text(workflow.transcript)
                            .font(.system(.caption, design: .monospaced))
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(minHeight: 150)
                }
            }
            .padding(24)
            .frame(minWidth: 480, minHeight: 160, alignment: .topLeading)
        }
        .defaultSize(width: 530, height: 240)
        Settings { TrackTitleSettings() }
    }
}
