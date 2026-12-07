// Starting the worker's --properties command, reading what it writes, and saving a report (D-192, D-194, #349).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The worker prints one short line per revision (MEEDYA_PROPERTIES_FILE=<path>) and writes the model to that file, so no large
// line goes through the pipe (D-150). The file is read only if it is where the worker was told to put it, and only up to a
// size limit; the app removes the run files it has read.

import AppKit
import Foundation

/// One line of the worker's output.
enum PropertiesLine: Equatable {
    case file(String), status(String), error(String), other(String)

    static func parse(_ line: String) -> PropertiesLine {
        for (prefix, make) in [("MEEDYA_PROPERTIES_FILE=", PropertiesLine.file), ("MEEDYA_PROPERTIES_STATUS=", PropertiesLine.status),
                               ("MEEDYA_PROPERTIES_ERROR=", PropertiesLine.error)] where line.hasPrefix(prefix) {
            return make(String(line.dropFirst(prefix.count)))
        }
        return .other(line)
    }
}

enum PropertiesWorker {
    /// The largest model file the app will read.
    static let fileLimit = 64 * 1024 * 1024

    /// Where the worker keeps its cache and the files it writes for the app.
    static var cacheFolder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent(AppIdentity.bundleID).appendingPathComponent("Properties")
    }

    /// The worker's environment: the bundled MediaInfo, the cache folder and the build, on top of the app's own.
    static func environment(mediaInfo: URL, build: String, base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        var environment = WorkerText.environment(base)
        environment["MEEDYA_MEDIAINFO"] = mediaInfo.path
        environment["MEEDYA_PROPERTIES_CACHE"] = cacheFolder.path
        environment["MEEDYA_APP_BUILD"] = build
        // The locale is stated, not inherited: the tools then print the same text whatever the person's settings are.
        environment["LC_ALL"] = "en_US.UTF-8"
        environment["LANG"] = "en_US.UTF-8"
        environment["PYTHONIOENCODING"] = "utf-8"
        return environment
    }

    /// The worker's output a line at a time. Each line is read through WorkerText, so a byte that is not valid UTF-8 can
    /// never reach the screen as a replacement box without being counted, and hidden control characters are shown (#351).
    static func lines(_ handle: FileHandle) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let reader = Task {
                do {
                    var pending = Data()
                    for try await byte in handle.bytes {
                        if byte == 10 {
                            if pending.last == 13 { pending.removeLast() }
                            continuation.yield(WorkerText.text(pending))
                            pending.removeAll(keepingCapacity: true)
                        } else {
                            pending.append(byte)
                        }
                    }
                    if !pending.isEmpty { continuation.yield(WorkerText.text(pending)) }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in reader.cancel() }
        }
    }

    /// Start `remux_helper.py --properties <path>`. Output and errors come through one pipe.
    static func launch(script: URL, source: URL, mediaInfo: URL, build: String) throws -> (Process, Pipe) {
        let process = Process()
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = ["-B", "-u", script.path, "--properties", source.path]
        process.environment = environment(mediaInfo: mediaInfo, build: build)
        process.standardOutput = output
        process.standardError = output
        try process.run()
        try? output.fileHandleForWriting.close()
        return (process, output)
    }

    /// Read and remove one revision file. Nil when the file is not where the worker was told to write, is too big, or is damaged.
    static func load(_ path: String, in folder: URL = cacheFolder) -> PropertiesModel? {
        let url = URL(fileURLWithPath: path).standardizedFileURL
        let allowed = [folder.standardizedFileURL.path, (FileManager.default.temporaryDirectory.appendingPathComponent("MeedyaProperties")).standardizedFileURL.path,
                       URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("MeedyaProperties").standardizedFileURL.path]
        guard allowed.contains(url.deletingLastPathComponent().path),
              let size = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize, size <= fileLimit,
              let data = try? Data(contentsOf: url) else { return nil }
        if url.lastPathComponent.hasPrefix("run-") { try? FileManager.default.removeItem(at: url) }
        return try? PropertiesModel.decode(data)
    }
}

/// Saving a report as grouped text or as JSON (D-194), or saving what a raw view shows.
enum PropertiesExport {
    enum Format: String, CaseIterable { case text = "Text (grouped)", json = "JSON (schema 1, every source's value)" }

    /// Ask where to save, with a format choice. Returns an error sentence, or nil when saved or cancelled.
    @MainActor static func save(model: PropertiesModel, level: PropertiesLevel, search: String, show: PropertiesShow,
                                appVersion: String, name: String, directory: URL?, unfinished: Bool) -> String? {
        let panel = NSSavePanel()
        panel.title = "Save Report"
        panel.allowedContentTypes = [.plainText]
        panel.nameFieldStringValue = name + " properties.txt"
        panel.directoryURL = directory
        let chooser = NSPopUpButton(frame: .zero, pullsDown: false)
        chooser.addItems(withTitles: Format.allCases.map(\.rawValue))
        chooser.sizeToFit()
        let label = NSTextField(labelWithString: "Format:")
        let stack = NSStackView(views: [label, chooser])
        stack.spacing = 8
        stack.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        panel.accessoryView = stack
        guard panel.runModal() == .OK, var destination = panel.url else { return nil }
        let json = chooser.indexOfSelectedItem == 1
        if json, destination.pathExtension.lowercased() == "txt" { destination = destination.deletingPathExtension().appendingPathExtension("json") }
        if !json, destination.pathExtension.lowercased() == "json" { destination = destination.deletingPathExtension().appendingPathExtension("txt") }
        do {
            if json {
                try model.jsonExport().write(to: destination, options: .atomic)
            } else {
                var text = model.reportText(level: level, search: search, show: show, appVersion: appVersion,
                                            date: Self.dateText(Date()))
                if unfinished { text += "\nThe whole-file analysis was still running when this report was saved.\n" }
                try text.write(to: destination, atomically: true, encoding: .utf8)
            }
            return nil
        } catch {
            return "Could not save the report. \(error.localizedDescription)"
        }
    }

    /// Save the text a raw view shows (MediaInfo's text, FFprobe's JSON, the measurements).
    @MainActor static func saveRaw(_ text: String, name: String, suffix: String, directory: URL?) -> String? {
        let panel = NSSavePanel()
        panel.title = "Save Report"
        panel.allowedContentTypes = [suffix == "json" ? .json : .plainText]
        panel.nameFieldStringValue = name + "." + suffix
        panel.directoryURL = directory
        guard panel.runModal() == .OK, let destination = panel.url else { return nil }
        do {
            try (text + "\n").write(to: destination, atomically: true, encoding: .utf8)
            return nil
        } catch {
            return "Could not save the report. \(error.localizedDescription)"
        }
    }

    static func dateText(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter.string(from: date)
    }
}
