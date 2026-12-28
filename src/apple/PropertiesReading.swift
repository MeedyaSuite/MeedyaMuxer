// Starting the worker's --properties command, reading what it writes, and saving a report (D-192, D-194, #349).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The worker prints one short line per revision (MEEDYA_PROPERTIES_FILE=<path>) and writes the model to that file, so no large
// line goes through the pipe (D-150). The file is read only if it is where the worker was told to put it, and only up to a
// size limit; the app removes the run files it has read.
// How it fits: PropertiesView.swift and MacRemuxHelperApp.swift call `PropertiesWorker.launch` to start the Python worker
// (src/engine/remux_helper.py) in its --properties mode, read its output with `PropertiesWorker.lines`, turn each line into a
// `PropertiesLine` with `parse`, and load the finished model file with `PropertiesWorker.load`. `PropertiesExport` writes
// reports to disk through a save panel. The worker is run as an external program with Foundation's Process
// (https://developer.apple.com/documentation/foundation/process) and Pipe (https://developer.apple.com/documentation/foundation/pipe).

// AppKit supplies the save panel and its accessory controls (https://developer.apple.com/documentation/appkit/nssavepanel).
import AppKit
// Foundation supplies Process, Pipe, FileManager, URL and Data (https://developer.apple.com/documentation/foundation).
import Foundation

/// One line of the worker's output.
///
/// The kinds of line the worker prints, and what each carries.
/// - `file`: the path of a revision file holding the model (MEEDYA_PROPERTIES_FILE=).
/// - `status`: a short progress message for the screen (MEEDYA_PROPERTIES_STATUS=).
/// - `error`: a failure sentence for the screen (MEEDYA_PROPERTIES_ERROR=).
/// - `other`: any other line (tool noise), kept so it can be logged.
enum PropertiesLine: Equatable {
    // The four kinds, each carrying the text after its prefix. Equatable lets tests compare parsed lines.
    case file(String), status(String), error(String), other(String)

    /// Sorts one output line into a `PropertiesLine`.
    /// - Parameter line: one decoded line of the worker's output.
    /// - Returns: the matching case with the prefix removed, or `.other(line)` when no prefix matches.
    static func parse(_ line: String) -> PropertiesLine {
        // Try each known prefix in turn; `make` is the enum case used as a function. The `where` clause skips pairs that do not match.
        for (prefix, make) in [("MEEDYA_PROPERTIES_FILE=", PropertiesLine.file), ("MEEDYA_PROPERTIES_STATUS=", PropertiesLine.status),
                               ("MEEDYA_PROPERTIES_ERROR=", PropertiesLine.error)] where line.hasPrefix(prefix) {
            // Strip the prefix (dropFirst) and build the case from what is left.
            return make(String(line.dropFirst(prefix.count)))
        }
        // No known prefix: keep the whole line as `other`.
        return .other(line)
    }
}

/// Starting the worker, reading its output and loading its result file. Everything here is a static helper; there is no state.
enum PropertiesWorker {
    /// The largest model file the app will read.
    // 64 MB: a model file larger than this is refused, so a damaged or hostile file cannot exhaust memory.
    static let fileLimit = 64 * 1024 * 1024

    /// Where the worker keeps its cache and the files it writes for the app.
    // The caches directory of the current user (a computed property, so it is looked up each time).
    /// The caches folder of the current user; looked up each time because it is computed.
    static var cacheFolder: URL {
        // First match of the list of cache folders for this user, then the app's own folder, then "Properties" inside it.
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent(AppIdentity.bundleID).appendingPathComponent("Properties") // the app's own folder (its bundle id) and then "Properties" inside it
    }

    /// The worker's environment: the bundled MediaInfo, the cache folder and the build, on top of the app's own.
    ///
    /// - Parameters:
    ///   - mediaInfo: the bundled MediaInfo program.
    ///   - build: the app's build number, passed on so the worker records which build made a report.
    ///   - base: the starting environment (the app's own by default; tests pass their own).
    /// - Returns: the environment dictionary for `Process.environment`.
    static func environment(mediaInfo: URL, build: String, base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        // WorkerText.environment adjusts the base (see WorkerText.swift); the other keys are then set on top.
        var environment = FFmpegChoiceSetting.workerBase(WorkerText.environment(base))
        // Tell the worker where the MediaInfo program is.
        environment["MEEDYA_MEDIAINFO"] = mediaInfo.path
        // Tell the worker where to keep its cache.
        environment["MEEDYA_PROPERTIES_CACHE"] = cacheFolder.path
        // Tell the worker which app build it serves.
        environment["MEEDYA_APP_BUILD"] = build
        // The second-eye check switch (D-298): "1" on, "0" off.
        environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
        // The locale is stated, not inherited: the tools then print the same text whatever the person's settings are.
        // LC_ALL and LANG fix the locale; the worker's tools then print the same text whatever the person's settings are.
        environment["LC_ALL"] = "en_US.UTF-8"
        // Same reason as above.
        environment["LANG"] = "en_US.UTF-8"
        // Make Python read and write UTF-8 whatever the locale says.
        environment["PYTHONIOENCODING"] = "utf-8"
        // Hand back the finished environment.
        return environment
    }

    /// The worker's output a line at a time. Each line is read through WorkerText, so a byte that is not valid UTF-8 can
    /// never reach the screen as a replacement box without being counted, and hidden control characters are shown (#351).
    ///
    /// - Parameter handle: the read end of the pipe the worker writes to.
    /// - Returns: a stream of lines that ends when the pipe closes, or fails if reading fails. Cancelling the stream stops the reader.
    static func lines(_ handle: FileHandle) -> AsyncThrowingStream<String, Error> {
        // Bridge from a background Task to `for try await` in the caller (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/concurrency/).
        AsyncThrowingStream { continuation in
            // Separate Task: the caller is never blocked (cancelled via onTermination).
            let reader = Task {
                // Read errors are caught below.
                do {
                    // Bytes of the line being built.
                    var pending = Data()
                    // Async sequence of single bytes.
                    for try await byte in handle.bytes {
                        // 10 is the line feed that ends a line.
                        if byte == 10 {
                            // Drop a carriage return (13) of a CRLF ending.
                            if pending.last == 13 { pending.removeLast() }
                            // Decode through WorkerText (invalid UTF-8 is counted, control characters are shown) and hand the line out.
                            continuation.yield(WorkerText.text(pending))
                            // Empty the buffer but keep its memory for the next line.
                            pending.removeAll(keepingCapacity: true)
                        // Not a line end: keep the byte.
                        } else {
                            // Add it to the line being built.
                            pending.append(byte)
                        }
                    }
                    // Output that ends without a final line feed still counts as a line.
                    if !pending.isEmpty { continuation.yield(WorkerText.text(pending)) }
                    // No more output: end the stream normally.
                    continuation.finish()
                // A reading error.
                } catch {
                    // End the stream with that error.
                    continuation.finish(throwing: error)
                }
            }
            // If the caller stops listening, stop the reading task too.
            continuation.onTermination = { _ in reader.cancel() }
        }
    }

    /// Start `remux_helper.py --properties <path>`. Output and errors come through one pipe.
    ///
    /// - Parameters:
    ///   - script: the worker script (remux_helper.py).
    ///   - source: the media file to describe.
    ///   - mediaInfo: the bundled MediaInfo program.
    ///   - build: the app's build number.
    /// - Returns: the running Process and the Pipe carrying its output (the write end is already closed here).
    /// - Throws: whatever `Process.run()` throws, for example when /usr/bin/python3 is missing.
    static func launch(script: URL, source: URL, mediaInfo: URL, build: String) throws -> (Process, Pipe) {
        // The Process object that will run the worker.
        let process = Process()
        // One pipe carries both output and errors, so the lines arrive in order.
        let output = Pipe()
        // The system Python 3, the one the rest of the app uses.
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // -B: do not write .pyc files; -u: unbuffered output so lines arrive as they are printed; then the script and its option.
        process.arguments = ["-B", "-u", script.path, "--properties", source.path]
        // Give the worker the environment built above.
        process.environment = environment(mediaInfo: mediaInfo, build: build)
        // Output goes to the pipe.
        process.standardOutput = output
        // Errors go to the same pipe.
        process.standardError = output
        // Start the program (does not wait for it to finish).
        try process.run()
        // Close this side's copy of the write end, so the reader sees end-of-file when the worker exits; try? ignores a close error.
        try? output.fileHandleForWriting.close()
        // Hand both back.
        return (process, output)
    }

    /// Read and remove one revision file. Nil when the file is not where the worker was told to write, is too big, or is damaged.
    ///
    /// - Parameters:
    ///   - path: the path the worker printed after MEEDYA_PROPERTIES_FILE=.
    ///   - folder: the cache folder to trust (tests pass another).
    /// - Returns: the decoded model, or nil. A file named `run-...` is deleted once read, so files of finished runs do not pile up.
    static func load(_ path: String, in folder: URL = cacheFolder) -> PropertiesModel? {
        // Normalise the path (removes .. and extra slashes) so the folder test below cannot be fooled.
        let url = URL(fileURLWithPath: path).standardizedFileURL
        // The folders a model file may be in: the cache folder and the two spellings of the temporary folder (they can differ, for example /var and /private/var).
        let allowed = [folder.standardizedFileURL.path, (FileManager.default.temporaryDirectory.appendingPathComponent("MeedyaProperties")).standardizedFileURL.path,
                       URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("MeedyaProperties").standardizedFileURL.path]
        // Accept the file only if it sits directly in an allowed folder, is not larger than the limit, and can be read; otherwise return nil.
        guard allowed.contains(url.deletingLastPathComponent().path),
              // The second condition: the file's size must be known and no larger than the limit.
              let size = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize, size <= fileLimit,
              // The third condition: the file must be readable as bytes.
              let data = try? Data(contentsOf: url) else { return nil }
        // Decode the JSON model; try? turns a decoding error into nil.
        let model = try? PropertiesModel.decode(data)
        // Delete a `run-` file now that it has been read and decoded; try? ignores a failed delete.
        if url.lastPathComponent.hasPrefix("run-") { try? FileManager.default.removeItem(at: url) }
        // The decoded model, or nil.
        return model
    }
}

/// Saving a report as grouped text or as JSON (D-194), or saving what a raw view shows.
///
/// Presents NSSavePanel dialogs, so the save functions run on the main thread (@MainActor).
enum PropertiesExport {
    // The two formats offered in the save panel; the raw value is the menu title.
    /// The two formats the save panel offers; the raw value is the menu title.
    enum Format: String, CaseIterable { case text = "Text (grouped)", json = "JSON (schema 1, every source's value)" }

    /// Ask where to save, with a format choice. Returns an error sentence, or nil when saved or cancelled.
    ///
    /// - Parameters:
    ///   - model: the report model.
    ///   - level: how much detail to include.
    ///   - search: the filter text in use, so the saved report matches the screen.
    ///   - show: which sources to show.
    ///   - appVersion: written into the report header.
    ///   - name: the file name to suggest, without extension.
    ///   - directory: the folder the panel opens in.
    ///   - unfinished: true when the whole-file analysis had not finished, which is noted at the end of the text report.
    @MainActor static func save(model: PropertiesModel, level: PropertiesLevel, search: String, show: PropertiesShow,
                                appVersion: String, name: String, directory: URL?, unfinished: Bool) -> String? {
        // The standard save dialog.
        let panel = NSSavePanel()
        // Window title.
        panel.title = "Save Report"
        // Plain text is the starting file type; it is swapped for .json below when JSON is chosen.
        panel.allowedContentTypes = [.plainText]
        // Suggested file name.
        panel.nameFieldStringValue = name + " properties.txt"
        // Folder to open in (nil lets the system choose).
        panel.directoryURL = directory
        // A pop-up menu for the format, shown in the panel.
        let chooser = NSPopUpButton(frame: .zero, pullsDown: false)
        // One item per format.
        chooser.addItems(withTitles: Format.allCases.map(\.rawValue))
        // Size it to fit its titles.
        chooser.sizeToFit()
        // Caption for the pop-up.
        let label = NSTextField(labelWithString: "Format:")
        // Lay the caption and the pop-up side by side.
        let stack = NSStackView(views: [label, chooser])
        // Eight points between them.
        stack.spacing = 8
        // Eight points of margin round the group.
        stack.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        // Show the group in the panel (the accessory view).
        panel.accessoryView = stack
        // Show the panel and wait. Anything but OK (cancel) ends here with nil, meaning "no error, nothing saved".
        guard panel.runModal() == .OK, var destination = panel.url else { return nil }
        // Item 1 is JSON.
        let json = chooser.indexOfSelectedItem == 1
        // If JSON is chosen but the name still ends in .txt, change the extension to .json.
        if json, destination.pathExtension.lowercased() == "txt" { destination = destination.deletingPathExtension().appendingPathExtension("json") }
        // And the other way round.
        if !json, destination.pathExtension.lowercased() == "json" { destination = destination.deletingPathExtension().appendingPathExtension("txt") }
        // Writing can fail (disk full, no permission).
        do {
            // JSON export.
            if json {
                // Write the JSON atomically (to a temporary file first, then renamed) so a failure cannot leave a half-written report.
                try model.jsonExport().write(to: destination, options: .atomic)
            } else {
                // Text report.
                // Build the text from the model with the same filters as the screen, stamped with the app version and the date.
                var text = model.reportText(level: level, search: search, show: show, appVersion: appVersion,
                                            date: Self.dateText(Date()))
                // Say in the file itself when the whole-file analysis had not finished.
                if unfinished { text += "\nThe whole-file analysis was still running when this report was saved.\n" }
                // Write as UTF-8, atomically.
                try text.write(to: destination, atomically: true, encoding: .utf8)
            }
            // Saved: no error to report.
            return nil
        // The save threw an error; it is turned into text below.
        } catch {
            // A plain-English sentence for the screen.
            return "Could not save the report. \(error.localizedDescription)"
        }
    }

    /// Save the text a raw view shows (MediaInfo's text, FFprobe's JSON, the measurements).
    ///
    /// - Parameters:
    ///   - text: the text to save.
    ///   - name: file name without extension.
    ///   - suffix: "json" or "txt"; sets the extension and the file type.
    ///   - directory: folder the panel opens in.
    /// - Returns: an error sentence, or nil when saved or cancelled.
    @MainActor static func saveRaw(_ text: String, name: String, suffix: String, directory: URL?) -> String? {
        // The standard save dialog.
        let panel = NSSavePanel()
        // Window title.
        panel.title = "Save Report"
        // JSON gets the JSON type, anything else plain text.
        panel.allowedContentTypes = [suffix == "json" ? .json : .plainText]
        // Suggested name with its extension.
        panel.nameFieldStringValue = name + "." + suffix
        // Folder to open in.
        panel.directoryURL = directory
        // Show the panel and stop here on cancel.
        guard panel.runModal() == .OK, let destination = panel.url else { return nil }
        // Writing can fail.
        do {
            // Add a final newline and write as UTF-8, atomically.
            try (text + "\n").write(to: destination, atomically: true, encoding: .utf8)
            // Saved.
            return nil
        // The save threw an error; it is turned into text below.
        } catch {
            // A plain-English sentence for the screen.
            return "Could not save the report. \(error.localizedDescription)"
        }
    }

    /// Turns a date into the short text used in the report header, for example 2026-12-07 14:30 (24-hour, the user's current time zone). Parameter `date`: the moment to show.
    static func dateText(_ date: Date) -> String {
        // A formatter converts dates to text; the format is fixed so reports look the same in any locale setting.
        let formatter = DateFormatter()
        // Year-month-day then hour:minute in 24-hour time.
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        // Convert and return.
        return formatter.string(from: date)
    }
}
