// The chapter editor: a tree of chapter sets and chapters, a details pane, checks, undo, import and export, and saving.
// Copyright © 2026 MWBM Partners. All rights reserved.

// The worker does everything to the file (src/engine/chapters.py, chapter_files.py, chapter_save.py); this side shows the list,
// makes the person's changes to a copy of it in memory, asks the worker to check it, and only after the person agrees
// asks it to save (docs/plans/chapter-editor-and-release-items.md, section 6; decisions D-119, D-120, D-121).
// Nothing here launches by itself and nothing plays unless a person presses Play in the player.

// What is in this file, in the order it appears:
//   - ChapterWorker: starts the Python helper (remux_helper.py) as a child process for one chapter command and
//     returns its JSON reply. It also keeps a list of running helpers so a tab or the whole app can stop them.
//   - ChapterLanguages and LanguageTagService: the language choices for chapter names, checked by the helper.
//   - ChapterTarget, ChapterPurpose, ChapterOutcome: what opens the editor and how it ends.
//   - ChapterSession: the model behind one open editor tab. It holds the chapter list the person is editing, the
//     list as the file holds it, the problems the helper found, and the undo history. The views further down this
//     file read from it and call its methods; the list types (ChapterDocument, Chapter, ChapterPath) are defined
//     in other Swift files of the app.
//   - The SwiftUI views (tree, details pane, sheets) that show a session.
// The chapters themselves are stored in the media file by the helper: Matroska chapters
// (https://www.matroska.org/technical/chapters.html) or MP4/QuickTime chapter tracks
// (https://developer.apple.com/documentation/quicktime-file-format/chapter_lists).
// Swift language reference: https://docs.swift.org/swift-book/documentation/the-swift-programming-language/
// AppKit and SwiftUI are Apple's macOS user interface frameworks, imported on the next two lines.
// Imports AppKit: Process, NSAlert, panels and other desktop classes used further down.
// AppKit is imported here for Process users such as NSAlert, NSOpenPanel and NSApp, which SwiftUI does not provide on its own.
import AppKit
// Imports SwiftUI, the declarative view framework (https://developer.apple.com/documentation/swiftui).
import SwiftUI

// MARK: - Talking to the worker

/// One run of the worker's chapter commands. They print one `MEEDYA_CHAPTERS=` line, and fail with a plain
/// `Chapters: ...` line on standard error.
/// The only door through which the chapter editor talks to the Python helper. An `enum` with no cases is used as a
/// namespace: it can never be created, so everything in it is `static`. Each call starts one `python3` process,
/// reads its single reply line and returns it, or throws a `Failure` whose message is fit to show the person.
/// Side effects: starts and stops child processes (https://developer.apple.com/documentation/foundation/process).
enum ChapterWorker {
    /// The one error this type throws. `LocalizedError` makes `error.localizedDescription` return `message`, so a
    /// caller can show any error straight to the person.
    struct Failure: LocalizedError {
        // The plain-English text shown to the person.
        let message: String
        // Satisfies `LocalizedError`: the system reads this property when it needs a message for the error.
        var errorDescription: String? { message }
    }

    // Every successful reply from the helper is one line that starts with this text; anything else is noise.
    private static let prefix = "MEEDYA_CHAPTERS="

    /// The helper processes that are running now, so that closing a tab or quitting can stop them. A stop is SIGTERM:
    /// a read, check, import or export only reads the file, and a save finishes its short publish step first (the helper
    /// holds back a stop during it, see job_control.unstoppable) and otherwise removes its staged copy.
    /// One helper process plus who started it (a tab) and whether it was stopped on purpose.
    /// It is a class (not a struct) so the registry and the running task share the same object.
    private final class Running {
        // The Foundation process object (a child program).
        let process: Process
        // Identity of the tab that asked for this run, or nil for a run that belongs to no tab. ObjectIdentifier compares
        // by address, so it does not keep the tab alive.
        let owner: ObjectIdentifier?
        // Set to true by `Registry.stop` so the caller can tell "stopped at the person's request" from a real failure.
        var stopped = false
        // Plain initialiser: stores both values.
        /// Stores the process and its owner; `stopped` starts false and is set later by the registry.
        init(_ process: Process, _ owner: ObjectIdentifier?) { self.process = process; self.owner = owner }
    }

    /// The list of helper processes that are running now. Several tabs can run helpers at once, and the stop request
    /// comes from the main thread while the processes are started from background tasks, so every access takes a lock.
    /// `@unchecked Sendable` tells the compiler "trust me, this is safe to share between threads"; the lock is what
    /// makes that true (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/concurrency/).
    private final class Registry: @unchecked Sendable {
        // A mutual-exclusion lock guarding `items`.
        private let lock = NSLock()
        // The running helpers, oldest first.
        private var items: [Running] = []
        /// Add a run to the list.
        // Lock, change the list, unlock; the three statements share one line because each is a single short step.
        /// Add a run to the list under the lock (see the line below for why it is one line).
        func add(_ item: Running) { lock.lock(); items.append(item); lock.unlock() }
        /// Take a run off the list once it has finished. `removeAll { $0 === item }` removes by object identity
        /// (`===`), not by value, because `Running` objects have no notion of equality.
        func remove(_ item: Running) { lock.lock(); items.removeAll { $0 === item }; lock.unlock() }
        /// Ask every run to stop: the runs of one tab, or all runs when `owner` is nil.
        /// - Parameter owner: the tab's identity, or nil for every tab.
        func stop(owner: ObjectIdentifier?) {
            // `defer` runs the unlock when the function leaves, however it leaves, so the lock can never stay held.
            lock.lock(); defer { lock.unlock() }
            // Visit only the runs that belong to the tab (or all of them when no tab was named).
            for item in items where owner == nil || item.owner == owner {
                // Mark it stopped first so the waiting code knows the end was requested, not a crash.
                item.stopped = true
                // terminate() sends SIGTERM (a polite "please stop"); the helper holds that back during its short publish step.
                if item.process.isRunning { item.process.terminate() }
            }
        }
        // The number of runs now in progress, read under the lock. `stopAll` polls it.
        var count: Int { lock.lock(); defer { lock.unlock() }; return items.count }
    }

    // The one shared registry for the whole app.
    private static let registry = Registry()

    /// Ask the helper runs of one tab (or all, with nil) to stop. Returns at once.
    /// - Parameter owner: the tab that started the runs, or nil for all tabs.
    // `owner.map(ObjectIdentifier.init)` turns an optional object into an optional identity; nil stays nil.
    /// Stop one tab's helper runs, or all of them when `owner` is nil.
    static func stop(owner: AnyObject?) { registry.stop(owner: owner.map(ObjectIdentifier.init)) }

    /// Stop every helper run and give them up to `seconds` to finish; a save in its publish step needs a moment.
    /// - Parameter seconds: how long to wait before giving up (the helper may still be running afterwards).
    /// Blocks the calling thread while it waits, so use it only on quit.
    static func stopAll(waitingUpTo seconds: Double) {
        // nil means "all tabs".
        registry.stop(owner: nil)
        // The moment at which waiting stops.
        let deadline = Date().addingTimeInterval(seconds)
        // Poll every 50 ms until no run is left or the deadline passes. Thread.sleep blocks this thread only.
        while registry.count > 0 && Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
    }

    /// The reply JSON of one command. `argument` is a file path (`--read-chapters`) or a JSON job.
    /// - Parameters:
    ///   - script: the `remux_helper.py` file inside the app.
    ///   - mode: the command-line switch that picks the helper's job (such as `--check-chapters`).
    ///   - argument: the one argument the switch takes, passed as a single argv entry.
    ///   - owner: the tab that asked, so that a stop request can find this run (nil means no tab).
    /// - Returns: the JSON text that followed `MEEDYA_CHAPTERS=` on the helper's last matching output line.
    /// - Throws: `Failure` with a plain message when the helper cannot start, is stopped, prints a
    ///   `Chapters: ...` failure line, or prints no answer.
    /// `async` means the caller can wait without blocking the screen
    /// (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/concurrency/).
    static func reply(script: URL, mode: String, argument: String, owner: AnyObject? = nil) async throws -> Data {
        // Remember who asked, as an identity that does not keep the tab alive.
        let ownerID = owner.map(ObjectIdentifier.init)
        // Command-line arguments have a size limit in the operating system; 900,000 bytes keeps well inside it.
        guard argument.utf8.count < 900_000 else {
            // Refuse early with a message the person can understand rather than let the process fail to start.
            throw Failure(message: "There are too many chapters to send to the helper in one go.")
        }
        // Run the blocking work on a background thread so the user interface stays responsive. `.value` waits for it and
        // rethrows anything it throws.
        return try await Task.detached(priority: .userInitiated) {
            // The child process object.
            let worker = Process()
            // A pipe the helper's output flows into.
            let output = Pipe()
            // The system Python 3 that ships with macOS developer tools; the helper is written for 3.9.
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B: do not write .pyc files into the app. -u: unbuffered output so lines arrive at once. -X faulthandler: print
            // a traceback if Python itself crashes. Then the script, the mode switch and its single argument.
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, mode, argument]
            // Start from the app's own environment so the helper finds the same PATH and home folder.
            var environment = FFmpegChoiceSetting.workerBase()
            // The app's Info.plist as a dictionary (empty if it cannot be read).
            let info = Bundle.main.infoDictionary ?? [:]
            // Tell the helper which app version is running; it writes the version into its log file.
            environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown")
            // The setting "Make MP4 and MOV files web-optimised" governs a chapter save too (D-116, D-122); the worker
            // treats a missing value as on, so it is always passed, exactly as the main worker launch does.
            // "1" or "0", read from the saved setting.
            environment["MEEDYA_WEB_OPTIMISED"] = WebOptimisedSetting.isOn ? "1" : "0"
            // The second-eye check switch (D-298).
            environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
            // The picture limits and the location setting (Settings, Pictures; D-129, D-131), as the main launch passes them.
            // merge(...) copies the picture settings in; the closure picks the new value if a key exists twice.
            environment.merge(PictureSettings.environment) { _, new in new }
            // Hand the finished environment to the process.
            worker.environment = environment
            // Run the helper in the folder that holds the script. Reason not recorded.
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            // One stream for both: the worker prints its reply on standard output and one plain failure line on
            // standard error, and a failure line starts with "Chapters: ".
            // Standard output goes into the pipe.
            worker.standardOutput = output
            // Standard error goes into the same pipe, so one read sees both.
            worker.standardError = output
            // Create the bookkeeping object and register it so a stop request can find it.
            let running = Running(worker, ownerID)
            // Add it to the shared list.
            registry.add(running)
            // Whatever happens next, take the run off the list when this closure ends.
            defer { registry.remove(running) }
            // Start the process. A failure to start (missing python3, no permission) is turned into a plain message.
            do { try worker.run() } catch { throw Failure(message: "The chapter helper could not be started.") }
            // Close our copy of the write end of the pipe: otherwise reading to end-of-file would wait forever, because the
            // pipe is only finished when every writer has closed it.
            try? output.fileHandleForWriting.close()
            // Read everything the helper prints, until it ends.
            let printed = output.fileHandleForReading.readDataToEndOfFile()
            // Wait for the exit status to become available.
            worker.waitUntilExit()
            // A stop that the person asked for is reported as such, not as a helper fault.
            if running.stopped { throw Failure(message: "Stopped at your request.") }
            // Decode the bytes as UTF-8 text (bad bytes become the replacement character) and split into lines.
            let lines = String(decoding: printed, as: UTF8.self).split(separator: "\n").map(String.init)
            // A clean exit plus a `MEEDYA_CHAPTERS=` line is the success case; the last such line wins in case of stray output.
            if worker.terminationStatus == 0, let line = lines.last(where: { $0.hasPrefix(prefix) }) {
                // Everything after the prefix is the JSON; return it as bytes.
                return Data(line.dropFirst(prefix.count).utf8)
            }
            // A failed run prints one line starting "Chapters: " which is already plain English; show it without the prefix.
            if let line = lines.last(where: { $0.hasPrefix("Chapters: ") }) {
                // Drop the prefix and show the rest.
                throw Failure(message: String(line.dropFirst("Chapters: ".count)))
            }
            // A stop that arrived before the helper wrote its own failure line is shown as it is.
            if let line = lines.last(where: { $0.hasPrefix("Stopped at your request") }) { throw Failure(message: line) }
            // Last resort: show the final non-empty line the helper printed (an indented trace line is not an explanation, #581), or a generic message if there was nothing.
            throw Failure(message: lines.last { !$0.isEmpty && !$0.hasPrefix(prefix) && !$0.hasPrefix(" ") && !$0.hasPrefix("\t") } ?? "The chapter helper stopped without an answer.")
        // `.value` waits for the detached task and rethrows what it threw; the whole closure is the blocking read of one helper run.
        }.value
    }

    /// Like `reply`, for a command that takes a while and reports how far it is (`--chapter-analyse`, #294): the helper's
    /// progress and step lines reach `onBatch` in bounded batches (D-150, `OutputBatcher`) while it runs, and the one
    /// `MEEDYA_CHAPTERS=` answer is still returned at the end. Stop works as for `reply` (SIGTERM through the registry);
    /// the helper then keeps what it read so far and answers with a partial result, or says it was stopped.
    /// - Parameters:
    ///   - script: the `remux_helper.py` file inside the app.
    ///   - mode: the command-line switch (such as `--chapter-analyse`).
    ///   - argument: the one argument the switch takes.
    ///   - owner: the tab that asked, so that a stop request can find this run (nil means no tab).
    ///   - onBatch: called from a background thread, at most about eight times a second, with what arrived since the last call.
    /// - Returns: the JSON text that followed `MEEDYA_CHAPTERS=`.
    /// - Throws: `Failure` with a plain message, as `reply` does.
    static func stream(script: URL, mode: String, argument: String, owner: AnyObject? = nil,
                       onBatch: @escaping @Sendable (OutputBatcher.Batch) -> Void) async throws -> Data {
        // Remember who asked, as an identity that does not keep the tab alive.
        let ownerID = owner.map(ObjectIdentifier.init)
        // The same size guard as `reply`.
        guard argument.utf8.count < 900_000 else {
            // Same early refusal as `reply`, so a huge list never reaches the operating system's argument limit.
            throw Failure(message: "There are too many chapters to send to the helper in one go.")
        }
        // Run the blocking work off the main thread, exactly as `reply` does.
        return try await Task.detached(priority: .userInitiated) {
            // The child process and the pipe its output flows into (standard output and error together, as in `reply`).
            let worker = Process()
            let output = Pipe() // the pipe that carries the helper's output
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3") // the system Python 3, as in `reply`
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, mode, argument] // same flags as `reply`: no .pyc files, unbuffered output, crash tracebacks, then script, mode and argument
            // The same environment as `reply`: the app's own, the version, the web-optimised setting and the picture limits.
            var environment = FFmpegChoiceSetting.workerBase()
            let info = Bundle.main.infoDictionary ?? [:] // the app's Info.plist as a dictionary, empty if unreadable
            environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown") // the helper writes the app version into its log
            environment["MEEDYA_WEB_OPTIMISED"] = WebOptimisedSetting.isOn ? "1" : "0" // "1" when the web-optimised setting is on, "0" when off
            // The second-eye check switch (D-298).
            environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
            environment.merge(PictureSettings.environment) { _, new in new } // merge the picture settings in; on a duplicate key the new value wins
            worker.environment = environment // hand the finished environment to the process
            worker.currentDirectoryURL = script.deletingLastPathComponent() // run in the script's folder, as `reply` does (reason not recorded)
            worker.standardOutput = output // standard output goes into the pipe
            worker.standardError = output // standard error goes into the same pipe
            // Register the run so a stop request can find it, and take it off the list however this closure ends.
            let running = Running(worker, ownerID)
            registry.add(running) // add the run to the shared list so a stop request can find it
            defer { registry.remove(running) } // take the run off the list however this closure ends
            do { try worker.run() } catch { throw Failure(message: "The chapter helper could not be started.") } // start the process; a failure to start is turned into a plain message
            // Close our copy of the write end so that reading ends when the helper does.
            try? output.fileHandleForWriting.close()
            // Lines go to the batcher (for the window) and to the reader (for the final answer); one lock guards the
            // splitter and the reader because the read loop is the only writer but `finish` runs after it.
            let batcher = OutputBatcher()
            var splitter = ChapterLineSplitter() // cuts the byte stream into whole lines, even when a piece ends mid-line
            var reader = ChapterReplyReader() // keeps only the answer, failure, stop and last plain lines (see ChapterReplyReader)
            let handle = output.fileHandleForReading // the read end of the pipe
            // A second thread hands batches to the window while this one reads: `drain` returns nil when it is too soon.
            let pump = Task.detached(priority: .utility) {
                // Keep draining until the reader side has called finish().
                while !batcher.isFinished {
                    // Hand over a batch if enough time has passed since the last one (drain returns nil when it is too soon).
                    if let batch = batcher.drain(now: Date().timeIntervalSinceReferenceDate) { onBatch(batch) }
                    // Sleep 60 ms (60,000,000 nanoseconds) between checks, about 16 checks a second; the batcher itself limits calls to about eight a second.
                    try? await Task.sleep(nanoseconds: 60_000_000)
                }
            }
            // Read until the pipe closes. `availableData` returns an empty value only at the end of the stream.
            while true {
                // Blocks until bytes arrive; an empty value means the helper closed the pipe.
                let piece = handle.availableData
                // End of output: leave the read loop.
                if piece.isEmpty { break }
                // Send each finished line to the window's batcher and to the answer reader.
                for line in splitter.add(piece) { batcher.add(line); reader.add(line) }
            }
            // The helper may end without a final line break; process the leftover text as a line too.
            if let last = splitter.finish() { batcher.add(last); reader.add(last) }
            worker.waitUntilExit() // wait for the exit status so terminationStatus is valid
            batcher.finish() // tell the pump task there is no more output so its loop ends
            // Wait for the pump task to finish; `_ =` discards the unused result.
            _ = await pump.value
            // What arrived after the last periodic batch.
            if let batch = batcher.drain(now: Date().timeIntervalSinceReferenceDate, force: true) { onBatch(batch) }
            // An answer printed before or because of a stop (a partial result) is still returned; a stop without an
            // answer is reported as the person's request, not as a helper fault.
            switch reader.outcome(status: worker.terminationStatus) {
            case .answer(let data): return data // a clean exit with an answer line: return the JSON bytes
            case .failure(let message): // everything else is a failure with a plain sentence
                // A stop the person asked for is reported as such, whichever last line the helper printed.
                if running.stopped { throw Failure(message: "Stopped at your request.") }
                // Otherwise show the helper's own sentence.
                throw Failure(message: message)
            }
        // `.value` waits for the detached task, as in `reply`.
        }.value
    }

    /// Run a command and return every line it printed (for the disc commands, which print one answer line among others).
    /// Set up, environment, stop handling and the shared run list are exactly those of `reply`; reading is the line
    /// cutting of `stream`, without the batching.
    /// - Parameters:
    ///   - script: the `remux_helper.py` file inside the app.
    ///   - mode: the command-line switch (such as `--list-disc`).
    ///   - argument: the one argument the switch takes.
    ///   - owner: who asked, so that a stop request can find this run (nil means nobody in particular).
    ///   - onLine: called from a background thread for each whole line as it arrives (nil to ignore).
    /// - Returns: the exit status and every line, in order, without line breaks.
    /// - Throws: `Failure` when the argument is too big, the helper cannot start, or the person stopped it.
    static func lines(script: URL, mode: String, argument: String, owner: AnyObject? = nil,
                      onLine: (@Sendable (String) -> Void)? = nil) async throws -> (status: Int32, lines: [String]) {
        // Remember who asked, as an identity that does not keep the owner alive.
        let ownerID = owner.map(ObjectIdentifier.init)
        // The same size guard as `reply`, with a sentence that fits what is sent here.
        guard argument.utf8.count < 900_000 else {
            throw Failure(message: "There is too much to send to the helper in one go.")
        }
        // Run the blocking work off the main thread, as `reply` does.
        return try await Task.detached(priority: .userInitiated) {
            let worker = Process() // the child process
            let output = Pipe() // the pipe that carries the helper's output (standard output and error together)
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3") // the system Python 3, as in `reply`
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, mode, argument] // same flags as `reply`
            // The same environment as `reply`.
            var environment = FFmpegChoiceSetting.workerBase()
            let info = Bundle.main.infoDictionary ?? [:] // the app's Info.plist as a dictionary, empty if unreadable
            environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown")
            environment["MEEDYA_WEB_OPTIMISED"] = WebOptimisedSetting.isOn ? "1" : "0"
            environment[RemoteSecondViewSetting.environmentKey] = RemoteSecondViewSetting.isOn ? "1" : "0"
            environment.merge(PictureSettings.environment) { _, new in new }
            worker.environment = environment
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            worker.standardOutput = output
            worker.standardError = output
            // Register the run so a stop request (or quitting the app) can find it.
            let running = Running(worker, ownerID)
            registry.add(running)
            defer { registry.remove(running) }
            do { try worker.run() } catch { throw Failure(message: "The helper could not be started.") }
            try? output.fileHandleForWriting.close() // close our copy of the write end so reading ends with the helper
            var splitter = ChapterLineSplitter() // cuts the byte stream into whole lines
            var all: [String] = [] // every line, in order
            let handle = output.fileHandleForReading // the read end of the pipe
            // Read until the pipe closes; an empty piece means the end.
            while true {
                let piece = handle.availableData
                if piece.isEmpty { break }
                for line in splitter.add(piece) { all.append(line); onLine?(line) }
            }
            // A last line with no line break.
            if let last = splitter.finish() { all.append(last); onLine?(last) }
            worker.waitUntilExit() // the exit status is valid only after this
            // A stop the person asked for is reported as such.
            if running.stopped { throw Failure(message: "Stopped at your request.") }
            return (worker.terminationStatus, all)
        }.value
    }

    /// Run a command with a JSON job and read the reply as `Reply`.
    /// - Parameters:
    ///   - type: the type to decode the reply into (passed so Swift can infer the generic `Reply`).
    ///   - script: the helper script file.
    ///   - mode: the helper's command-line switch.
    ///   - job: any `Encodable` value; it is sent as JSON text.
    ///   - owner: the tab that asked (for stop requests).
    /// - Returns: the decoded reply.
    /// - Throws: `Failure` from `reply`, or a `Failure` when the reply is not the shape `Reply` expects.
    /// `Job` and `Reply` are generic type parameters
    /// (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/generics/);
    /// Encodable/Decodable come from Codable (https://developer.apple.com/documentation/swift/codable).
    static func call<Job: Encodable, Reply: Decodable>(_ type: Reply.Type, script: URL, mode: String, job: Job, owner: AnyObject? = nil) async throws -> Reply {
        // Turn the job into JSON bytes. A failure to encode throws the system's own error.
        let data = try JSONEncoder().encode(job)
        // Pass the JSON text as the single command-line argument and wait for the reply.
        let answer = try await reply(script: script, mode: mode, argument: String(decoding: data, as: UTF8.self), owner: owner)
        // Decode the reply with JSONDecoder (https://developer.apple.com/documentation/foundation/jsondecoder); if the
        // shape is not what we expect, say so in plain words instead of showing a decoding error.
        do { return try JSONDecoder().decode(Reply.self, from: answer) } catch {
            throw Failure(message: "The helper's answer could not be read.") // a reply that does not decode is reported in plain words, not as a decoding error
        }
    }

    /// `--read-chapters PATH`, or with the picture folder `{"path": PATH, "pictureFolder": FOLDER}` so that the file's own
    /// chapter pictures are stored there.
    /// - Parameters:
    ///   - script: the helper script file.
    ///   - path: the media file to read chapters from.
    ///   - pictureFolder: when given, the helper stores the file's own chapter pictures there.
    ///   - owner: the tab that asked (for stop requests).
    /// - Returns: what the helper found: the chapter list, facts about the file, problems and losses.
    /// - Throws: `Failure` with a plain message.
    static func read(script: URL, path: String, pictureFolder: URL? = nil, owner: AnyObject? = nil) async throws -> ChapterReadReply {
        // By default the argument is just the path, the older simple form of the command.
        var argument = path
        // `if let pictureFolder,` is the Swift 5.7 shorthand for `if let pictureFolder = pictureFolder`.
        if let pictureFolder,
           // The JSON form is used only when the folder could be encoded; otherwise the plain path argument stays.
           let data = try? JSONSerialization.data(withJSONObject: ["path": path, "pictureFolder": pictureFolder.path]) {
            // When a folder was given, switch to the JSON form so the helper gets both values.
            argument = String(decoding: data, as: UTF8.self)
        }
        // Ask the helper; `--read-chapters` is the read command.
        let answer = try await reply(script: script, mode: "--read-chapters", argument: argument, owner: owner)
        // Decode into the typed reply, with a plain message if the shape is wrong.
        do { return try JSONDecoder().decode(ChapterReadReply.self, from: answer) } catch {
            throw Failure(message: "The helper's answer could not be read.") // same plain wording as `call` when the reply does not fit ChapterReadReply
        }
    }
}

/// What `--save-chapters` prints.
/// What `--save-chapters` prints: the path written and the file's identifying numbers afterwards.
struct ChapterSaveReply: Decodable {
    // The path of the saved file, as text.
    var saved: String
    // Numbers that identify the file as it is now: device, inode, size and times as the helper reads them (chapter_files.revision), so that a later step can see if something else changed the file.
    var revision: [Int64]
}

/// What `--modify-chapters` prints: the whole list after the bulk change. A struct that conforms to Decodable
/// can be filled from JSON automatically by `JSONDecoder`.
struct ChapterModifyReply: Decodable {
    // The list after the change.
    var document: ChapterDocument
    // A plain sentence when part of the change was done a simpler way (for example sub-chapter times rounded instead of lined up with pictures); absent otherwise.
    var notice: String?
    // For "Generate Chapter Pictures": how many pictures were made, and the worker's sentences (why none were, the approximate-colours note).
    var pictures: Int?
    var pictureMessages: [String]?
    // For "blank-chapters" and "generate-pictures": the ids of the chapters in which every picture was blank (D-394).
    var blankIds: [UInt64]?
}
// What `--import-chapters` prints: the imported list and the kind of file it came from. `private` because
// only this file uses it.
/// What `--import-chapters` prints: the imported list and the kind of file it came from.
private struct ChapterImportReply: Decodable { var document: ChapterDocument; var kind: String }
// What `--export-chapters` prints: the path of the file the helper wrote.
/// What `--export-chapters` prints: the path of the file the helper wrote.
private struct ChapterExportReply: Decodable { var path: String }

// MARK: - Languages

/// The languages a chapter name may be in: the app's own list, which the worker checks against too.
/// Never created: used as a place to keep the language constants.
enum ChapterLanguages {
    // The short list shown first in the language menu: (code, English name). Codes are ISO 639 / BCP 47 tags
    // (https://www.rfc-editor.org/rfc/rfc5646.html); "und" means "undetermined", the Matroska default for unknown.
    static let common: [(code: String, name: String)] = [
        ("und", "Undetermined"), ("en", "English"), ("fr", "French"), ("de", "German"), ("es", "Spanish"),
        ("it", "Italian"), ("pt", "Portuguese"), ("nl", "Dutch"), ("sv", "Swedish"), ("da", "Danish"),
        ("nb", "Norwegian"), ("fi", "Finnish"), ("pl", "Polish"), ("ru", "Russian"), ("uk", "Ukrainian"),
        ("cs", "Czech"), ("hu", "Hungarian"), ("el", "Greek"), ("tr", "Turkish"), ("he", "Hebrew"), ("ar", "Arabic"),
        ("hi", "Hindi"), ("ja", "Japanese"), ("ko", "Korean"), ("zh", "Chinese")]

    /// Every tag in language-names.txt (inside the app), lower case. Empty where that file is not found.
    /// A closure that runs once, the first time `listed` is used, because the property is `static let`
    /// (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/properties/).
    /// Every tag in language-names.txt (inside the app), lower case. Empty where that file is not found.
    // A closure that runs once, the first time `listed` is used, because the property is `static let`
    // (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/properties/).
    static let listed: Set<String> = {
        // Find the text file inside the app bundle; guard-let leaves with an empty set if it is missing or unreadable.
        guard let url = Bundle.main.url(forResource: "language-names", withExtension: "txt"),
              // Second condition of the guard: the file must also be readable as UTF-8 text.
              let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        // The tags found so far; a Set removes duplicates.
        var tags = Set<String>()
        // Walk the file line by line; `.newlines` splits on any kind of line ending.
        for line in text.components(separatedBy: .newlines) {
            // Remove leading and trailing spaces.
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            // Skip comment lines (starting with #) and lines with no `=`; the part before `=` holds the tags.
            guard !trimmed.hasPrefix("#"), let equals = trimmed.firstIndex(of: "=") else { continue }
            // A line may list several tags separated by commas (aliases of one language).
            for key in trimmed[..<equals].split(separator: ",") {
                // Normalise: trim and lower-case, because language tags are not case sensitive.
                let tag = key.trimmingCharacters(in: .whitespaces).lowercased()
                // Accept only tag-shaped text: 2 to 8 letters, then optional "-subtag" parts of 1 to 8 letters or digits
                // (the BCP 47 shape). Anything else in the file is ignored.
                if tag.range(of: "^[a-z]{2,8}(-[a-z0-9]{1,8})*$", options: .regularExpression) != nil { tags.insert(tag) }
            }
        }
        // Hand back the finished set; the closing `()` after the brace runs the closure now.
        return tags
    // The trailing `()` runs the closure once, the first time `listed` is read.
    }()

    /// True when the worker has said the tag is valid (D-123); until it has answered, the common languages and the
    /// app's own list stand in. The worker checks every tag again when the chapters are checked.
    // One-line wrapper: the shared service owns the answers.
    /// Asks the shared service whether a tag is valid; see the service for how answers are collected.
    static func isValid(_ tag: String) -> Bool { LanguageTagService.shared.isValid(tag) }
}

/// The language lists and the check of each typed tag, both asked of the worker once and kept. The app holds no
/// language rules of its own (D-123).
/// `ObservableObject` lets SwiftUI views redraw when a `@Published` value changes
/// (https://developer.apple.com/documentation/combine/observableobject).
final class LanguageTagService: ObservableObject {
    // One shared instance for the whole app.
    static let shared = LanguageTagService()

    // The helper's lists of languages, or nil until they have been read. Views watch it.
    @Published private(set) var lists: LanguageTagLists?
    // A plain-English problem text if the lists could not be read.
    @Published private(set) var listsProblem: String?
    /// Worker answers by the typed text in lower case.
    // The helper's verdicts on tags that were typed, kept so the same tag is never asked twice.
    @Published private(set) var checks: [String: LanguageCheck] = [:]
    // True while the lists are being fetched, so only one fetch runs at a time.
    private var loading = false
    // The tags that have been asked about and have not been answered yet.
    private var asking = Set<String>()
    // Guards `loading` and `asking`, which are touched from background tasks.
    private let lock = NSLock()

    // The helper script inside the app bundle, or nil if the app was built without it.
    private var script: URL? { Bundle.main.url(forResource: "remux_helper", withExtension: "py") }

    /// Fetch the language lists from the helper once. Calling it again while a fetch runs or after success does nothing.
    /// Side effects: starts one helper process; later sets `lists` or `listsProblem` on the main thread.
    func loadLists() {
        // Decide under the lock whether to start; the closure returns Bool and `withLock` hands that back.
        let start = lock.withLock { () -> Bool in
            // Do nothing if already loaded, already loading, or there is no script.
            guard lists == nil, !loading, script != nil else { return false }
            // Claim the job.
            loading = true
            // Tell the caller to go ahead.
            return true
        }
        // Leave unless we claimed the job and have a script.
        guard start, let script else { return }
        // A `Task` runs this asynchronous work without blocking the caller.
        Task {
            // Errors from the helper are caught below.
            do {
                // Ask the helper for its language lists; "-" is a placeholder argument because the switch needs one.
                let data = try await ChapterWorker.reply(script: script, mode: "--language-tags", argument: "-")
                // Decode the JSON into the typed lists.
                let decoded = try JSONDecoder().decode(LanguageTagLists.self, from: data)
                // Published values must change on the main thread, so hop there to store the result and clear any old problem.
                await MainActor.run { self.lists = decoded; self.listsProblem = nil }
            // The catch clause receives any error thrown by the language-list request or its decoding.
            } catch {
                // On any failure, remember a plain-English reason: the helper's own message if it gave one, otherwise a generic one.
                let text = (error as? ChapterWorker.Failure)?.message ?? "The language lists could not be read."
                // Show the problem on the main thread.
                await MainActor.run { self.listsProblem = text }
            }
            // Release the claim so a later call may try again after a failure.
            lock.withLock { loading = false }
        }
    }

    /// The helper's verdict on a tag if it has already given one.
    /// - Parameter tag: the typed text; matching ignores case.
    /// - Returns: the verdict, or nil when the tag has not been checked yet.
    func cached(_ tag: String) -> LanguageCheck? { checks[tag.lowercased()] }

    /// Ask the worker about a typed tag, unless it has already answered.
    /// - Parameter tag: the typed text; matching ignores case.
    func ask(_ tag: String) {
        // Case-insensitive key: tags are not case sensitive.
        let key = tag.lowercased()
        // Decide under the lock whether to ask, so two quick calls cannot both start a helper.
        let skip = lock.withLock { () -> Bool in
            // Skip empty text, tags already answered and tags already being asked.
            let skip = key.isEmpty || checks[key] != nil || asking.contains(key) || script == nil
            // Record that we are asking so a second request does not start another helper.
            if !skip { asking.insert(key) }
            // Return the decision.
            return skip
        }
        // Nothing to do, or no script to ask with.
        guard !skip, let script else { return }
        // Background task: the screen does not wait.
        Task {
            // `try?` turns a failure into nil: a failed check just leaves the tag unanswered.
            if let data = try? await ChapterWorker.reply(script: script, mode: "--check-language", argument: tag),
               // Decode the verdict.
               let check = try? JSONDecoder().decode(LanguageCheck.self, from: data) {
                // Store it on the main thread so views refresh.
                await MainActor.run { self.checks[key] = check }
            }
            // Allow asking again later.
            lock.withLock { _ = asking.remove(key) }
        }
    }

    /// Whether a tag is acceptable. The worker's answer wins; before it answers, the common list and the bundled list are used.
    /// - Parameter tag: the language tag as typed.
    func isValid(_ tag: String) -> Bool {
        // The helper has answered: use its verdict.
        if let check = cached(tag) { return check.valid }
        // No answer yet: compare lower-case.
        let lower = tag.lowercased()
        // Accept if in the common list or the bundled list.
        return ChapterLanguages.common.contains { $0.code == lower } || ChapterLanguages.listed.contains(lower)
    }

    // The settings key under which the recently used tags are kept.
    private static let recentKey = "RecentLanguageTags"

    /// The tags used lately (a per-viewer convenience kept in the app's settings).
    // Read the saved list from UserDefaults (https://developer.apple.com/documentation/foundation/userdefaults);
    // an empty list when nothing is saved.
    var recent: [String] { UserDefaults.standard.stringArray(forKey: Self.recentKey) ?? [] }

    /// Remember that a tag was used, moving it to the front of the recent list.
    /// Side effect: writes to the app's saved settings.
    /// - Parameter tag: the tag just used.
    func remember(_ tag: String) {
        // `LanguageTagComposer.remember` returns the new ordered list (defined in another file); store it.
        UserDefaults.standard.set(LanguageTagComposer.remember(tag, in: recent), forKey: Self.recentKey)
    }
}

// MARK: - What opens the editor

/// Why the editor is open: to change the chapters of the file itself, or to choose the chapters of the file a remux makes.
/// Equatable lets code compare two purposes with `==`.
/// Why the editor is open: to change the chapters of the file itself, or to choose the chapters of the file a remux makes.
/// Equatable lets code compare two purposes with `==`.
enum ChapterPurpose: Equatable {
    // Edit the chapters of the existing file and save them back into it.
    case replaceFile
    /// The format the new file will have (such as "MP4").
    // Choose chapters for a file that a remux will create; the String is the output format name.
    case newOutput(String)
}

/// The ids of the chapters whose automatic blank-chapter removal the person undid, for one file (D-394). A class, so the editor and
/// the app share one record; it is kept for as long as the app keeps the file's chapter choices, so a reopen or a second
/// Generate Chapter Pictures does not remove them again.
final class BlankRemovalMemory {
    // The chapter ids (UIDs) not to remove again.
    var undone: Set<UInt64> = []
}

/// What the editor was opened for: the file, the reason, the helper script and any chapters chosen earlier.
/// `Identifiable` gives SwiftUI a stable `id` to tell targets apart.
struct ChapterTarget: Identifiable {
    /// Files whose chapters can be saved in place: what the worker's `--save-chapters` takes.
    // The lower-case file extensions the helper can write chapters into.
    static let editable: Set<String> = ["mkv", "mka", "mk3d", "webm", "mp4", "m4a", "m4v", "mov", "mp3", "flac", "ogg", "opus", "oga"]
    /// Whether a file's chapters can be saved in place.
    /// - Parameter url: the file.
    /// - Returns: true when its extension (any case) is in `editable`.
    static func canEdit(_ url: URL) -> Bool { editable.contains(url.pathExtension.lowercased()) }

    // A fresh unique id per target.
    let id = UUID()
    // The media file being edited.
    let source: URL
    // Why the editor is open.
    let purpose: ChapterPurpose
    // The helper script file to use.
    let script: URL
    /// Chapters chosen earlier for this remux, shown again when the editor is reopened.
    var existing: ChapterDocument? // optional: nil when no earlier choice exists and the file's own list is used
    /// This file's earlier choice about making pictures for chapters without one (D-370); nil: the setting applies.
    var pictureChoice: Bool? = nil
    /// The chapters whose automatic removal the person undid for this file (D-394), kept by the app between openings of the editor.
    var blankMemory = BlankRemovalMemory()
    /// Asked at Save time for an in-place save: given the file, the sentence to show when a job in the queue needs that
    /// file (so the save would replace it under the job), or nil when the way is clear. nil closure: no queue to ask (D-315, #506).
    var queueClash: ((URL) -> String?)?
}

/// How the editor ended, passed back to whoever opened it.
enum ChapterOutcome {
    // The person closed it without a result.
    case closed
    /// A file was saved with new chapters (the original is in the Trash).
    // The associated value lists the URLs of the saved files.
    case saved([URL])
    /// The chapters a remux should write, or nil for the file's own.
    // The associated value is the chosen list.
    /// The second value is this file's choice about making pictures for chapters without one (D-370): nil means the setting applies.
    case use(ChapterDocument?, pictures: Bool? = nil)
}

// MARK: - One file's chapter list

/// A bulk change the person asked for (the sheet that asks for its details is `ChapterBulkSheet`).
/// `String` raw values give each case a text; `CaseIterable` lets a menu list every case; `Identifiable` is
/// needed by SwiftUI lists and sheets.
/// A bulk change the person asked for (the sheet that asks for its details is `ChapterBulkSheet`).
/// `String` raw values give each case a text; `CaseIterable` lets a menu list every case; `Identifiable` is
/// needed by SwiftUI lists and sheets.
enum ChapterBulkKind: String, CaseIterable, Identifiable {
    // All the kinds of bulk change.
    case shift, stretch, language, rename, sort, generate, renumber
    // The id is the case's text.
    var id: String { rawValue }

    /// The menu and sheet title of each kind.
    var title: String {
        // One title per case, in plain words.
        switch self {
        case .shift: return "Shift all times" // menu text for the shift change
        case .stretch: return "Stretch or squeeze times" // menu text for the stretch change
        case .language: return "Set the language of all names" // menu text for the language change
        case .rename: return "Rename by pattern" // menu text for the rename change
        case .sort: return "Sort by start time" // menu text for the sort change
        case .generate: return "Generate sub-chapters" // menu text for the generate change
        case .renumber: return "Renumber sub-chapters" // menu text for the renumber change
        }
    }
}

/// A request to open the bulk sheet: which change, and which chapter was selected when it was asked for.
struct ChapterBulkRequest: Identifiable {
    // Unique id so SwiftUI can present the sheet as an item.
    let id = UUID()
    // Which change.
    var kind: ChapterBulkKind
    // The chapter that was selected, if any.
    var selection: ChapterPath?
}

/// How the window uses the one undo manager it has: a change to a list, with a name for the Edit menu.
/// The model for one editor tab. It holds the working copy of the chapter list and everything derived from it, and
/// it is the only place that changes the list, so every change can be undone and checked. `@MainActor` means all its
/// code runs on the main thread, which is what SwiftUI needs for anything it reads
/// (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/attributes/).
/// Side effects: runs helper processes (read, check, modify, import, export, save), writes picture files into a
/// temporary folder, and holds a "stay awake" request while busy.
@MainActor
final class ChapterSession: ObservableObject, Identifiable {
    // Unique id for this session.
    let id = UUID()
    // The media file being edited.
    let source: URL
    // Edit in place, or choose for a remux.
    let purpose: ChapterPurpose
    // The helper script file.
    let script: URL
    // Chapters chosen earlier for a remux, used instead of the file's own when the editor reopens.
    private let starting: ChapterDocument?
    /// Asked when Save is pressed (the queue can change while the editor is open): the sentence to show when a waiting or
    /// running job needs this file, or nil. Set by the editor model from the target; nil means nothing to ask (D-315, #506).
    var queueClash: ((URL) -> String?)?

    // The working copy: what the person is changing. Starts empty until the first read finishes.
    @Published private(set) var document = ChapterDocument()
    /// The list as the file holds it, to tell what has changed and to go back to.
    // The list as the file holds it, to tell what has changed and to go back to.
    @Published private(set) var fileDocument = ChapterDocument()
    // Facts about the file (format, duration, whether it has video), nil until read.
    @Published private(set) var info: ChapterFileInfo?
    // The checks' complaints about the working copy.
    @Published private(set) var problems: [ChapterProblem] = []
    // What the chosen format would lose or alter when the chapters are written.
    @Published private(set) var losses: [LossItem] = []
    // Informational lines from the helper.
    @Published private(set) var notes: [String] = []
    // The chapter or chapter set highlighted in the tree.
    @Published var selection: ChapterPath?
    // The row whose name is being edited in place in the chapter list, or nil.
    @Published var renaming: ChapterPath?
    // Unique ids (UIDs) of rows that are folded shut in the tree. UInt64 because Matroska UIDs are 64-bit numbers.
    @Published private(set) var collapsed = Set<UInt64>()
    // The text shown in the status line.
    @Published var message = ""
    // True when `message` is an error (shown in red) rather than information.
    @Published var messageIsError = false
    // True while the helper is working; the property observer keeps the "stay awake" request in step.
    @Published private(set) var busy = false { didSet { refreshAwake() } }
    // True once a read has finished (successfully or after a save), so the views know to show the list.
    @Published private(set) var loaded = false
    // The open bulk-change sheet, if any.
    @Published var bulk: ChapterBulkRequest?
    // The open "Generate Edition from Chapter Filter" sheet, if any (#392; the sheet is in EditionFilterSheet.swift).
    @Published var editionFilter: EditionFilterOpening?
    // The open "Suggest Chapters" sheet, if any (#294; the sheet is in SuggestChaptersSheet.swift).
    @Published var suggest: SuggestOpening?
    /// The black-bar offer being looked at (D-133): nothing is cropped until the person chooses "Remove Bars" in its sheet.
    // What the black-bar sheet is showing.
    @Published var barsPreview: BarsPreview?
    /// Where this session's chapter pictures are kept (the worker reads them from here), and whether a picture is being made.
    // A folder for this session's chapter pictures.
    let pictureFolder: URL
    // True while a chapter picture is being made; also holds the Mac awake.
    @Published var picturesWorking = false { didSet { refreshAwake() } }
    /// This file's choice about making a picture for each chapter that has none (D-370): nil means the Settings choice applies.
    /// It belongs to this file and is not remembered for others.
    @Published var pictureChoice: Bool?
    /// How far "Generate Chapter Pictures" has got (0 to 1), or nil when it is not running.
    @Published var pictureFraction: Double?
    /// The worker's reason this file can give no chapter picture at all (Dolby Vision profile 5), or nil; asked once after the file is read.
    @Published private(set) var pictureFileReason: String?
    /// Asks the worker once whether this file can give chapters a picture (one probe and one colour check).
    func askPictureReason() {
        // Only a file with pictures can be refused for its colours.
        guard hasVideo, pictureFileReason == nil else { return }
        // The same question the Suggest Chapters sheet asks.
        let job = SuggestPicturesJob(source: source.path)
        // Asked in the background; a failed question changes nothing, because the worker refuses at the run too.
        Task { [weak self] in
            guard let self else { return }
            if let answer = try? await ChapterWorker.call(SuggestPicturesReply.self, script: self.script, mode: "--chapter-suggest", job: job, owner: self) {
                self.pictureFileReason = answer.reason
            }
        }
    }
    /// Whether pictures are made for chapters without one: the per-file choice, else the setting.
    var makesPictures: Bool { pictureChoice ?? ChapterPictureSettings.automatic }
    // Held while a save, a check or a chapter picture is being made, so that the Mac does not sleep in the middle (D-148).
    // The "stay awake" request, held only while busy.
    private var awakeHold: AwakeKeeper.Hold?

    /// Take or release the "stay awake" request to match whether work is going on.
    /// Side effect: asks `AwakeKeeper` (defined elsewhere in the app) to stop the Mac sleeping mid-save (D-148).
    private func refreshAwake() {
        // `??` keeps an existing hold and only makes a new one if there is none; otherwise release it by setting nil.
        if busy || picturesWorking { awakeHold = awakeHold ?? AwakeKeeper.shared.hold("editing chapters") } else { awakeHold = nil }
    }

    /// This file's own undo list, so that Undo in one tab never changes another tab. It lives and dies with the session, so
    /// it can never hold a step for a session that has gone (an UndoManager does not keep its targets alive).
    // This file's own undo history: Foundation's UndoManager records each change so Edit > Undo works per tab.
    let undoManager = UndoManager()
    /// Counts the jobs (a save, a check before using the list) during which the list must not change.
    // How many jobs currently forbid changes.
    @Published private(set) var lockCount = 0
    /// True while the list is being checked or saved: nothing can change it, so what is sent is what is kept.
    // A computed property: true while any job holds the lock.
    var locked: Bool { lockCount > 0 }
    /// What the lock is for, in plain words ("saving the chapters of song.mp3"), while it is held.
    // A plain-English reason, kept for the message shown to the person.
    private(set) var lockReason = ""
    /// Forbid changes to the list from now on (until a matching `unlock`). Calls nest: each `lock` needs its own `unlock`.
    /// - Parameter reason: plain words saying why, for the status line.
    func lock(_ reason: String = "") {
        // Count one more holder.
        lockCount += 1
        // Keep the reason if one was given.
        if !reason.isEmpty { lockReason = reason }
    }
    /// Release one hold on the list. The reason is cleared when the last holder lets go.
    func unlock() {
        // `max(0, ...)` stops the count going negative if unlock is called too often.
        lockCount = max(0, lockCount - 1)
        // Last holder gone: forget the reason.
        if lockCount == 0 { lockReason = "" }
    }
    /// Stop a read, import or check that is running for this tab. A save or use-check holds the lock and is left to the
    /// quit question instead.
    // Only a read, import or check is stopped; the lock means a save or use-check is running, which is not stopped here.
    /// Stops this tab's reads, imports and checks; skipped while a save or use-check holds the lock, so a save is never cut short.
    func stopReading() { if !locked { ChapterWorker.stop(owner: self) } }
    /// Turns a picture number into nanoseconds from the player's table, when it has one for this file.
    // A closure that turns a picture (frame) number into nanoseconds using the player's table; the default knows only
    // exact times. Settable so the player can replace it.
    var timeResolver: (ChapterTime) -> Int64? = { $0.knownNanoseconds }

    // The running delayed check, kept so a newer edit can cancel it.
    private var checkTask: Task<Void, Never>?
    // Remembers the last typing group and when it happened, for joining quick edits into one undo step.
    private var lastGroup: (key: String, time: Date)?

    /// The chapter ids whose automatic removal was undone (D-394); shared with the app so it outlives this window.
    let blankMemory: BlankRemovalMemory
    /// Creates a session without reading anything yet; call `load()` to read the file.
    /// - Parameters:
    ///   - source: the media file.
    ///   - purpose: edit in place or choose for a remux.
    ///   - script: the helper script file.
    ///   - starting: chapters chosen earlier, if any.
    init(source: URL, purpose: ChapterPurpose, script: URL, starting: ChapterDocument? = nil, blankMemory: BlankRemovalMemory = BlankRemovalMemory()) {
        // Where undone blank-chapter removals are remembered (D-394).
        self.blankMemory = blankMemory
        // Store the media file.
        self.source = source
        // Store the purpose.
        self.purpose = purpose
        // Store the script.
        self.script = script
        // Store the earlier chapters.
        self.starting = starting
        // Make a private folder for this session's chapter pictures, named by the session id.
        self.pictureFolder = ChapterPictureFolder.make(for: id)
        // Record that the folder is in use, so a cleanup by another window does not delete it.
        ChapterPictureFolder.markOpen(id)
        // Remove folders left behind by sessions that ended badly.
        ChapterPictureFolder.sweepOld()
    }

    // Runs when the session is destroyed.
    /// Runs when the session is destroyed: marks its picture folder closed and deletes it, so no temporary pictures remain.
    deinit {
        // Say the folder is no longer in use.
        ChapterPictureFolder.markClosed(id)
        // Delete the folder; `try?` ignores a failure because there is nothing more to do about it.
        try? FileManager.default.removeItem(at: pictureFolder)
    }

    // MARK: Facts

    /// The format whose limits the checks and loss list use.
    /// The helper's own name for the output format; for an in-place edit it is the file's real format, falling back to
    /// its extension if the file has not been read yet.
    var output: String {
        // Pick by purpose.
        switch purpose {
        // Existing file: ask for the helper's name of its format.
        case .replaceFile: return ChapterOutput.workerName(forFormat: info?.format ?? source.pathExtension)
        // New output: use the named format.
        case .newOutput(let format): return ChapterOutput.workerName(forFormat: format)
        }
    }

    // True when the working copy differs from the file's own list (Equatable comparison of the whole list).
    var dirty: Bool { document != fileDocument }
    // True when at least one problem is an error (warnings do not count).
    var hasErrors: Bool { problems.contains { $0.isError } }
    // How many problems are errors; `\.isError` is a key path used as a function.
    var errorCount: Int { problems.filter(\.isError).count }
    // True when the file has a video track (so picture numbers make sense); false if unknown.
    var hasVideo: Bool { info?.hasVideo ?? false }
    /// True when Suggest Chapters can be opened: the list is loaded, not locked or busy, and the file has pictures or sound.
    var canSuggest: Bool { loaded && !locked && !busy && info != nil }
    // The file's name without its folder, shown in messages.
    var name: String { source.lastPathComponent }

    /// Exact nanoseconds of a time; times the app cannot resolve count as 0 so arithmetic never fails.
    /// - Parameter time: a chapter time (exact, or a picture number).
    func ns(_ time: ChapterTime) -> Int64 { time.knownNanoseconds ?? timeResolver(time) ?? 0 }
    /// Nanoseconds of a time, or nil when it cannot be worked out yet (a picture number with no player table).
    /// - Parameter time: a chapter time.
    func knownNs(_ time: ChapterTime) -> Int64? { time.knownNanoseconds ?? timeResolver(time) }

    /// Text for a time in the list: a clock label, or "picture N" (counted from 1) for a picture number with no time.
    /// - Parameter time: the time, or nil.
    /// - Returns: the text, or an empty string when there is nothing to show.
    func timeText(_ time: ChapterTime?) -> String {
        // No time, no text.
        guard let time else { return "" }
        // Unknown without a player table: fall through to the picture-number case.
        guard let value = knownNs(time) else {
            // A picture number whose time is unknown is shown as a 1-based picture number, since people count from 1 while the model counts from 0.
            if case .frame(let number) = time { return "picture \(number + 1)" }
            // Nothing known: show nothing.
            return ""
        }
        // A known time: always the exact stored time to nine decimal places, whatever the output keeps (D-278).
        return ChapterClock.shown(value)
    }

    /// The width of a time column: wide enough for nine decimal places ("0:00:41.174000000"), the only form shown (D-278).
    var timeColumnWidth: CGFloat { 148 } // a fixed width in points; 148 fits "0:00:41.174000000" in the table's font

    /// Text for a length or position that is never written to the file as a chapter time (the file's length, a position on
    /// an ordered set's own clock): cut, not rounded, to nine places like the chapter times (D-278).
    /// - Parameter nanoseconds: the length or position.
    func lengthText(_ nanoseconds: Int64) -> String {
        // ChapterClock.label with places 9 cuts (does not round) the time to nine decimals, so what is shown matches what a save keeps.
        ChapterClock.label(nanoseconds, places: 9)
    }

    /// The note under a time box when the output would round the time, or nil when it would not (D-235 point 5).
    /// - Parameter time: the chapter time.
    func roundingNote(_ time: ChapterTime?) -> String? {
        // Needs a time that is known.
        guard let time, let value = knownNs(time) else { return nil }
        // The note says when the output format would round this time; it needs the format name (`output`) to decide.
        return ChapterClock.roundingNote(value, output: output)
    }

    // MARK: Loading

    /// Read the file with the helper and show what it found.
    /// - Parameters:
    ///   - keepingEdits: true to keep the list the person is editing and renew only the file's own list.
    ///   - afterSave: true when this read follows a save, so a failure is worded as "saved, but could not be read again".
    /// Side effects: starts a helper process; sets `busy`, `loaded`, `message` and the facts about the file.
    func load(keepingEdits: Bool = false, afterSave: Bool = false) async {
        // Show the busy state (and hold the Mac awake via the `busy` observer).
        busy = true
        // `defer` clears the busy state whichever way the function ends.
        defer { busy = false }
        // Errors from the helper are caught below.
        do {
            // Ask the helper to read the file's chapters; the picture folder is where it stores the file's own chapter pictures.
            let reply = try await ChapterWorker.read(script: script, path: source.path, pictureFolder: pictureFolder, owner: self)
            // Show the result in the window.
            adopt(reply, keepingEdits: keepingEdits)
        // A failed read: choose the wording by whether a save had just succeeded.
        } catch {
            // After a successful save the list is still valid, so say so honestly rather than look as if nothing happened.
            if afterSave {
                // The save worked; only the second read failed. Do not look as if nothing happened.
                // Treat the window as loaded so the person can still see and edit the list.
                loaded = true
                // Plain words: the save worked, only the re-read failed.
                message = "Saved, but the file could not be read again, so the window may not match it: \(error.localizedDescription)"
            } else {
                // A first read failed: there is no list to show.
                loaded = false
                // Show the helper's own plain-English reason, so the person knows why the file did not open.
                message = error.localizedDescription
            }
            // Show the message in the error colour.
            messageIsError = true
        }
    }

    /// Show what a read of the file found. With `keepingEdits` the list the person is editing stays as it is, so that edits
    /// made while a save was running are never thrown away; only the file's own list, and what depends on it, is renewed.
    /// - Parameters:
    ///   - reply: what the helper's read of the file returned.
    ///   - keepingEdits: true to leave the working copy and its checks alone.
    func adopt(_ reply: ChapterReadReply, keepingEdits: Bool = false) {
        // Store the facts about the file (format, duration and so on).
        info = reply.info
        // For a new output file, a chapter with a start and no end ends where the next one starts (D-369). This is the starting
        // point, not an edit: it is applied to the file's own list too, so the window is not "changed" and Undo cannot remove it.
        // An in-place edit (`.replaceFile`) is never filled: saving would write ends the file never had.
        let fresh: ChapterDocument
        if case .newOutput = purpose { fresh = ChapterListRules.filledEnds(in: reply.document, fileEnd: reply.info.duration) } else { fresh = reply.document }
        // Store the list as the file holds it, for the "changed" test and for Revert.
        fileDocument = fresh
        // Only replace the working copy when the person has no edits to protect.
        if !keepingEdits {
            // Chapters chosen earlier bring their pictures in their own folder; copy them here so the thumbnails show and a new Use can keep them.
            ChapterPictureFolder.restore(starting, into: pictureFolder)
            // Start from the chapters chosen earlier for a remux if there are any, otherwise from the file's own list.
            document = starting ?? fresh
            // A new list was loaded: no name box may stay open on a path that now means another chapter.
            renaming = nil
            // Take the helper's complaints that came with the read.
            problems = reply.problems
            // Take its list of details the output format cannot keep.
            losses = reply.losses
            // Select the first chapter set if there is one, otherwise nothing.
            selection = document.editions.isEmpty ? nil : ChapterPath(edition: 0)
        }
        // Informational lines from the helper (these always come from the file, so they are renewed in both cases).
        notes = reply.info.notes
        // The list can now be shown.
        loaded = true
        // Ask once whether this file can give pictures at all, for the Generate Chapter Pictures tooltip.
        askPictureReason()
        // Clear any older message: a fresh read has made it out of date.
        message = ""
        // Short blank chapters of the file's own list are removed now (D-394); chapters chosen earlier are never touched.
        if !keepingEdits, starting == nil { Task { await removeBlankOnOpen() } }
        // A check is needed when chapters were chosen earlier, when this is not an in-place edit, or when edits were kept.
        if starting != nil || purpose != .replaceFile || keepingEdits { scheduleCheck(after: 0) }
    }

    /// Throw away the edits and show the file's own list again. It is itself an undo step.
    func revert() {
        // Nothing to revert when the list already matches the file.
        guard dirty else { return }
        // `set` records the undo step under the name shown in the Edit menu.
        set(fileDocument, name: "Revert to File")
    }

    // MARK: Changing (every change is one undo step)

    /// Make a change. `group` joins quick changes of one field (typing a name) into one undo step.
    /// - Parameters:
    ///   - name: the undo step's name for the Edit menu.
    ///   - group: a key; changes with the same key within two seconds join into one undo step.
    ///   - select: nil leaves the selection alone; `.some(nil)` clears it; `.some(path)` selects `path`
    ///     (a double optional is used to tell "no change" from "select nothing").
    ///   - body: a closure that edits a copy of the list (`inout` lets it change the value it is given).
    /// Does nothing while the list is locked (a save or check is using it).
    func change(_ name: String, group: String? = nil, select: ChapterPath?? = nil, _ body: (inout ChapterDocument) -> Void) {
        // While a save or check holds the lock the list must not change, so what is sent is what is kept.
        guard !locked else { return }
        // Work on a copy so a change that turns out to be nothing is never recorded.
        var copy = document
        // Let the caller edit the copy.
        body(&copy)
        // If nothing really changed, make no undo step.
        guard copy != document else { return }
        // Record the new list and the undo step.
        set(copy, name: name, group: group)
        // Move the selection if the caller asked.
        if let select { selection = select }
    }

    /// Store a new list, register the undo step that restores the old one, and queue a check.
    /// - Parameters:
    ///   - new: the whole list to show.
    ///   - name: the undo step's name.
    ///   - group: the typing group (see `change`).
    private func set(_ new: ChapterDocument, name: String, group: String? = nil) {
        // Same lock rule as `change`: nothing may alter the list while a save or check is using it.
        guard !locked else { return }
        // The list before the change, which Undo will put back.
        let old = document
        // True when this call is itself the result of Undo or Redo.
        let during = undoManager.isUndoing || undoManager.isRedoing
        // Quick changes of one field join the previous step when they share the key and come within 2 seconds;
        // an Undo or Redo never joins.
        let joined = !during && group != nil && lastGroup?.key == group && Date().timeIntervalSince(lastGroup!.time) < 2
        // Publish the new list; SwiftUI redraws every view that shows it.
        document = new
        // The list changed (delete, undo, redo, add, any edit): a name box left open could now point at a different chapter, so close it.
        renaming = nil
        // Remember (or forget) the group so the next change can join it.
        if during { lastGroup = nil } else { lastGroup = group.map { ($0, Date()) } }
        // A new step is needed unless this one joined the last.
        if !joined {
            // Register the reverse change; when it runs it calls `set` again, which registers the redo.
            undoManager.registerUndo(withTarget: self) { target in target.set(old, name: name) }
            // The name shown in Edit > Undo.
            undoManager.setActionName(name)
        // A joined change refreshes the group's time so a long burst of typing stays one step.
        } else {
            // Restart the two-second window so a long burst of typing stays one undo step.
            lastGroup = (group!, Date())
        }
        // If the change removed the selected row, move the selection to a row that still exists.
        if let selection, !document.exists(selection) { self.selection = document.editions.isEmpty ? nil : ChapterPath(edition: min(selection.edition, document.editions.count - 1)) }
        // Queue a check after a short pause so the problem list follows the edit.
        scheduleCheck()
    }

    /// Check soon, after the person pauses. `after` is in milliseconds.
    /// - Parameter milliseconds: how long to wait for the person to pause (default 400); 0 means check at once.
    func scheduleCheck(after milliseconds: UInt64 = 400) {
        // A newer change replaces any check still waiting.
        checkTask?.cancel()
        // Start a delayed task; `[weak self]` stops the task keeping the session alive.
        checkTask = Task { [weak self] in
            // Wait; a cancelled sleep throws, and `try?` ignores that.
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            // A cancelled task must not go on to run a check.
            guard !Task.isCancelled else { return }
            // Run the check; the result is not needed here.
            _ = await self?.check(fromTimer: true)
        }
    }

    /// Ask the worker to check the list now. Turns picture numbers and milliseconds into the exact times the worker will
    /// write, and shows those. Returns the checked list, or nil when the helper could not be reached.
    /// - Parameter fromTimer: true for the delayed check that follows an edit, which must not rewrite a list that a
    ///   save or a check for use has already copied.
    @discardableResult
    /// Does nothing (returns nil) until the file has been read, because the checks need the file's facts.
    func check(fromTimer: Bool = false) async -> ChapterCheckReply? {
        // Not read yet: nothing to check.
        guard info != nil else { return nil }
        // Remember exactly which list was sent, so a later change to the working copy can be detected.
        let sent = document
        // The job: file, list, output format, whether picture numbers can be checked (only with video), and the picture settings.
        let job = ChapterCheckJob(source: source.path, document: sent, output: output, checkFrames: hasVideo,
                                  // The picture folder and the automatic-pictures setting, which the helper needs for picture checks.
                                  pictureFolder: pictureFolder.path, automaticPictures: makesPictures)
        do {
            // Hand the helper the job and wait for the checked list; call() decodes the JSON reply into ChapterCheckReply.
            let reply: ChapterCheckReply = try await ChapterWorker.call(ChapterCheckReply.self, script: script,
                                                                       mode: "--check-chapters", job: job, owner: self)
            // Only use the answer if the list has not changed while the helper was working; otherwise a newer check is coming.
            if sent == document {
                // Show the helper's complaints about this list in the checks pane.
                problems = reply.problems
                // Show what the output format would lose.
                losses = reply.losses
                // Show the helper's informational notes.
                notes = reply.notes
                // A timer's check never rewrites the list while a save or a check for using it has its own copy.
                // Adopt the exact times the helper worked out (picture numbers and milliseconds turned into the times it will
                // write). This writes `document` directly, not through `set`, so it is not an undo step.
                if !(fromTimer && locked), let exact = document.takingTimes(from: reply.document), exact != document {
                    document = exact // adopt the exact times; assigned directly, so it is not an undo step
                }
                // Clear an old "checks could not run" message now that a check has worked.
                if messageIsError, message.hasPrefix("The checks could not") { message = "" }
            }
            // Hand the reply back to callers that need it (saving, using the list).
            return reply
        // The helper could not be reached or failed.
        } catch {
            // Ignore failures for a list that has since changed.
            if sent == document {
                // Say plainly that the checks did not run.
                message = "The checks could not run: \(error.localizedDescription)"
                messageIsError = true // shown in the error colour
            }
            // nil tells the caller the check did not happen.
            return nil
        }
    }

    // MARK: Collapsing

    /// Whether a row is folded shut in the tree.
    /// - Parameter path: the chapter or set.
    func isCollapsed(_ path: ChapterPath) -> Bool {
        // Rows with no UID (0 means none yet) cannot be folded.
        guard let uid = uid(of: path), uid != 0 else { return false }
        // Folding is remembered by UID so it survives a move or an edit.
        return collapsed.contains(uid)
    }

    /// The UID (unique number) of a chapter or set, or nil if the path points at nothing.
    /// - Parameter path: the chapter or set.
    func uid(of path: ChapterPath) -> UInt64? {
        // Choose the set or the chapter lookup by what the path points at.
        path.isEdition ? document.edition(path)?.uid : document.chapter(at: path)?.uid
    }

    /// Fold or unfold one row.
    /// - Parameter path: the chapter or set.
    func toggle(_ path: ChapterPath) {
        // Only rows with a UID can be folded.
        guard let uid = uid(of: path), uid != 0 else { return }
        // Toggle membership in the folded set.
        if collapsed.contains(uid) { collapsed.remove(uid) } else { collapsed.insert(uid) }
    }

    /// Unfold every row.
    func expandAll() { collapsed = [] }

    /// Fold every row that has children. Rows with no children are never marked, so unfolding is never needed for them.
    func collapseAll() {
        // Build the set from every path; `compactMap` drops the nils.
        collapsed = Set(document.allPaths.compactMap { path in
            // A set has children if it holds chapters; a chapter has children if it has sub-chapters.
            let hasChildren = path.isEdition ? !(document.edition(path)?.chapters.isEmpty ?? true)
                : !(document.chapter(at: path)?.children.isEmpty ?? true)
            // Only a row with children is folded; others give nil and are dropped.
            return hasChildren ? uid(of: path) : nil
        })
    }

    /// The rows the tree shows, with their depth, in order.
    /// One line of the tree: the path, whether it has children, whether it is folded shut.
    struct Row: Identifiable {
        // Which chapter or set this row stands for.
        let path: ChapterPath
        // True when the row has sub-rows, so the view draws a fold arrow.
        let hasChildren: Bool
        // True when its children are hidden.
        let collapsed: Bool
        // Identifiable: SwiftUI needs a stable id; the path's text serves.
        var id: String { path.id }
    }

    /// The visible rows in tree order: sets in order, each followed by its chapters, depth first, skipping the children of
    /// folded rows.
    var visibleRows: [Row] {
        // The rows collected so far, in display order.
        var rows: [Row] = []
        // A local recursive function that adds a list of chapters and, unless folded, their children.
        /// Local recursive function: adds each chapter of `list` as a row and, unless it is folded shut, its children below it.
        func visit(_ list: [Chapter], _ base: ChapterPath) {
            // `enumerated()` gives each chapter and its position in the list.
            for (position, chapter) in list.enumerated() {
                // The path of this chapter, one level below `base`.
                let here = base.child(position)
                // A row is folded only if it has a UID and the UID is in the folded set.
                let shut = chapter.uid != 0 && collapsed.contains(chapter.uid)
                // Add this chapter's row, remembering whether it has children and whether it is folded.
                rows.append(Row(path: here, hasChildren: !chapter.children.isEmpty, collapsed: shut))
                // Only an unfolded chapter shows its children; recursion walks down to the deepest level.
                if !shut { visit(chapter.children, here) }
            }
        }
        // Walk the chapter sets in order.
        for (number, edition) in document.editions.enumerated() {
            // The path of this set: its position among the sets.
            let here = ChapterPath(edition: number)
            // A set is folded when it has a UID and that UID is in the folded set.
            let shut = edition.uid != 0 && collapsed.contains(edition.uid)
            // Add the set's own row first, then its chapters below it.
            rows.append(Row(path: here, hasChildren: !edition.chapters.isEmpty, collapsed: shut))
            // A folded set hides its chapters.
            if !shut { visit(edition.chapters, here) }
        }
        // Return the rows to the view.
        return rows
    }

    // MARK: Adding, removing, copying

    /// The language new names are written in: the one the first chapter's first name has.
    // The first name found on any chapter, or "und" (undetermined) when there are no names yet.
    /// The language new names are written in (the first name found on any chapter, or "und").
    var mainLanguage: String {
        // Paths of chapters only (not sets).
        for path in document.allPaths where !path.isEdition {
            // Use the language of that first name.
            if let name = document.chapter(at: path)?.names.first { return name.language }
        }
        // No chapter has a name yet: use "und", the Matroska and ISO 639 code for undetermined.
        return "und"
    }

    /// The chapters directly under a set or a chapter.
    /// - Parameter parent: the set or chapter.
    private func list(in parent: ChapterPath) -> [Chapter] {
        // Pick the right list; a path that points at nothing gives an empty list.
        parent.isEdition ? (document.edition(parent)?.chapters ?? []) : (document.chapter(at: parent)?.children ?? [])
    }

    /// A start for a chapter put at `index` in the list of `parent`: the player's position when it falls in the right
    /// place, otherwise a sensible one (the start of the parent, the end of the chapter before, or halfway).
    /// - Parameters:
    ///   - parent: the set or chapter the new chapter goes under.
    ///   - index: where in that list it goes.
    ///   - player: the player's position in nanoseconds, or nil.
    /// - Returns: the start time in nanoseconds.
    private func newStart(in parent: ChapterPath, at index: Int, player: Int64?) -> Int64 {
        // The chapters already in the list the new one will join.
        let siblings = list(in: parent)
        // The start of the chapter before, if any.
        let previous = index > 0 ? ns(siblings[index - 1].start) : nil
        // The start of the chapter after, if any.
        let next = index < siblings.count ? ns(siblings[index].start) : nil
        // A chapter must not start before its parent (a set starts at 0).
        let parentStart = parent.isEdition ? 0 : (document.chapter(at: parent).map { ns($0.start) } ?? 0)
        // The end of the parent, falling back to the file's length.
        let parentEnd = parent.isEdition ? info?.duration : (document.chapter(at: parent)?.end.map { ns($0) } ?? info?.duration)
        // The new chapter may not start before the previous one (or before its parent when it is first).
        let lower = previous ?? parentStart
        // Highest allowed start: the next chapter's start, else the parent's end, else 10 seconds after the lower bound.
        let upper = next ?? parentEnd ?? lower + 10 * ChapterClock.second
        // Use the player's position when it lies inside the allowed range (equal to the lower bound only for the first chapter).
        if let player, (previous == nil ? player >= lower : player > lower), player < upper { return player }
        // The first chapter with no usable player time starts at the lower bound.
        if previous == nil { return lower }
        // A last chapter starts where the previous one ends, when that end is a sensible value.
        if next == nil, let end = siblings[index - 1].end.map({ ns($0) }), end > lower, end < upper { return end }
        // Otherwise halfway between the bounds (at least 1 ns on).
        return lower + max((upper - lower) / 2, 1)
    }

    /// Build (without inserting) a new chapter.
    /// - Parameters:
    ///   - parent: the set or chapter it will go under.
    ///   - index: its position.
    ///   - player: the player's position, if any.
    ///   - document: the list being changed, used to make a unique chapter.
    ///   - time: an exact start to use instead of working one out.
    private func newChapter(in parent: ChapterPath, at index: Int, player: Int64?, in document: ChapterDocument,
                            time: ChapterTime? = nil) -> Chapter {
        // People count from 1: the default name is "Chapter 01" and so on.
        let number = index + 1
        // The given time, or one worked out by `newStart`.
        let start = time ?? .nanoseconds(newStart(in: parent, at: index, player: player))
        // The chapters already in the list the new one joins, so the name follows their style (two digits unless they have none).
        let siblings = list(in: parent)
        // The name uses the list's main language.
        return document.makeChapter(start: start, name: ChapterListRules.defaultName(number: number, among: siblings), language: mainLanguage)
    }

    /// The set a new top-level chapter goes in: the selected one, or the one holding the selection, or the first
    /// that can be edited.
    /// - Returns: the set's number, or nil when there is no set that can be edited.
    private func targetEdition() -> Int? {
        // A selected set that can be edited is used.
        if let selection, document.isEditable(ChapterPath(edition: selection.edition)) { return selection.edition }
        // Otherwise the first set that is not read-only.
        return document.editions.firstIndex { !$0.readOnly }
    }

    /// Put a chapter in and put the list in time order. Selects the new chapter.
    /// - Parameters:
    ///   - name: the undo step's name.
    ///   - parent: the set or chapter to add under.
    ///   - index: the position in that list.
    ///   - time: an exact start, or nil.
    ///   - player: the player's position, or nil.
    private func add(_ name: String, in parent: ChapterPath, at index: Int, time: ChapterTime? = nil, player: Int64? = nil) {
        // Filled in inside the closure so the new chapter can be found afterwards.
        var made: Chapter?
        // One undo step for the whole add.
        change(name) { document in
            // Build the chapter with a start time and a default name, using the copy of the list the closure was given.
            let chapter = newChapter(in: parent, at: index, player: player, in: document, time: time)
            // Keep it so it can be selected.
            made = chapter
            // Put the chapter into the list at that position.
            document.insert(chapter, into: parent, at: index)
            // Keep the list in start-time order.
            document.sortByTime { self.knownNs($0) }
            // Count generated names ("Chapter 3"...) again so the list stays in order after the insert (D-418).
            document.renumberGeneratedNames(in: parent)
        }
        // Select the new chapter wherever the sort moved it.
        if let uid = made?.uid, let path = document.path(ofChapter: uid) { selection = path }
        // Warn (not as an error) when another chapter starts at the same time.
        if let made, let clash = siblingsClash(made, in: parent) { message = clash; messageIsError = false }
    }

    /// A warning when another chapter in the same list starts at the same time as `chapter`, or nil.
    /// - Parameters:
    ///   - chapter: the new chapter.
    ///   - parent: the set or chapter whose list is compared.
    private func siblingsClash(_ chapter: Chapter, in parent: ChapterPath) -> String? {
        // A start that cannot be worked out cannot clash.
        guard let mine = knownNs(chapter.start) else { return nil }
        // The other chapters of the list.
        let others = list(in: parent).filter { $0.uid != chapter.uid }
        // True when any other has the same start.
        return others.contains { knownNs($0.start) == mine }
            // The ternary's true branch: the warning text; the other branch is nil (no warning).
            ? "The new chapter starts at the same time as another one. Change one of the times." : nil
    }

    /// Add a chapter next to the selection, or into the first set when nothing is selected.
    /// - Parameters:
    ///   - before: true to put it before the selected row, false after (or at the end of a set).
    ///   - path: the selected row, or nil.
    ///   - player: the player's position, or nil.
    func addChapter(before: Bool, relativeTo path: ChapterPath?, player: Int64?) {
        // Nothing selected: add into a set.
        guard let path else {
            // Use the target set, or the first set, and add at its end.
            if let number = targetEdition() ?? (document.editions.isEmpty ? nil : 0) { add("Add Chapter", in: ChapterPath(edition: number), at: list(in: ChapterPath(edition: number)).count, player: player) }
            // No chapter set exists yet, so one must be made first.
            else {
                // Make the first chapter set; a file with no chapters has no sets at all.
                change("Add Chapter") { $0.addEdition(at: 0) }
                // Then add the chapter to it.
                add("Add Chapter", in: ChapterPath(edition: 0), at: 0, player: player)
            }
            // The chapter was added, so there is nothing more to do.
            return
        }
        // A read-only set or its chapters cannot take a new chapter.
        guard document.isEditable(path) else { return }
        // A set selected: add at its start or its end.
        if path.isEdition {
            // Before: first, with no player time; after: last, with the player time.
            add("Add Chapter", in: path, at: before ? 0 : list(in: path).count, player: before ? nil : player)
        // A chapter selected: add as its neighbour.
        } else if let parent = path.parent, let position = path.chapter.last {
            // Put the new chapter before the selected one (same position) or after it (one further on).
            add("Add Chapter", in: parent, at: before ? position : position + 1, player: player)
        }
    }

    /// Add a chapter inside the selected chapter.
    /// - Parameters:
    ///   - path: the chapter that will hold the new one.
    ///   - player: the player's position, or nil.
    func addSubChapter(into path: ChapterPath, player: Int64?) {
        // Only chapters (not sets) can hold sub-chapters, and only if editable.
        guard !path.isEdition, document.isEditable(path) else { return }
        // Matroska limits how deeply chapters may nest.
        if path.depth >= ChapterDocument.deepest {
            // Tell the person why nothing happened.
            message = "Chapters can be nested up to \(ChapterDocument.deepest) levels. This one is already at the deepest level."
            // An information message, not an error.
            messageIsError = false
            // Do not add anything past the deepest allowed level.
            return
        }
        // The new chapter goes at the end of the sub-list.
        let count = list(in: path).count
        // Add the chapter at the end of the parent's sub-list.
        add("Add Sub-chapter", in: path, at: count, player: player)
        // Unfold the parent so the new chapter is visible.
        if let uid = uid(of: path), uid != 0 { collapsed.remove(uid) }
    }

    /// Add a chapter that starts at the player's position, next to the selection.
    func addAtPlayer(_ time: ChapterTime?) {
        // No time (for example the player is not showing this file): nothing to add.
        guard let time else { return }
        // Create the first set if there is none.
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        // Find a set that can be edited.
        guard let number = targetEdition() else { return }
        // Default: the top level of that set.
        var parent = ChapterPath(edition: number)
        // If a chapter is selected, add next to it (under its parent).
        if let selection, !selection.isEdition, let up = selection.parent { parent = up }
        // Put it at the end of that list.
        let at = list(in: parent).count
        // Add the chapter at the time the player is showing.
        add("Add Chapter at Player Position", in: parent, at: at, time: time)
    }

    /// Adds a chapter at time 0 of an editable set, creating the first set when the list has none.
    func addAtStart() {
        // Create the first set if there is none.
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        // Find a set that can be edited.
        guard let number = targetEdition() else { return }
        // Add at the very start (time 0) of that set.
        add("Add Chapter at Start", in: ChapterPath(edition: number), at: 0, time: .nanoseconds(0))
    }

    /// Adds a chapter a short step before the end of the file, creating the first set when the list has none.
    func addAtEnd() {
        // Without the file's length there is no "end" to add at.
        guard let duration = info?.duration else { return }
        // Create the first set if there is none.
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        // Find a set that can be edited.
        guard let number = targetEdition() else { return }
        // Step back from the end by one picture (or 1 ms at least) so the chapter starts inside the file.
        let step = max(info?.frameNs ?? 1_000_000, 1_000_000)
        // Add at the end of the set, a step before the file's end.
        add("Add Chapter at End", in: ChapterPath(edition: number), at: list(in: ChapterPath(edition: number)).count,
            time: .nanoseconds(max(duration - step, 0)))
    }

    /// Add a chapter set (a Matroska edition) before or after the selected one.
    /// - Parameters:
    ///   - before: true to insert before.
    ///   - path: the selected row, or nil to add at the end.
    func addEdition(before: Bool, relativeTo path: ChapterPath?) {
        // Where the new set goes: before or after the selected one, or at the end when none is selected.
        let index = path.map { before ? $0.edition : $0.edition + 1 } ?? document.editions.count
        // Placeholder for the new set's path; the closure below sets it to the real one.
        var made = ChapterPath(edition: index)
        // One undo step: the closure adds the set and reports where it landed.
        change("Add Chapter Set") { made = $0.addEdition(at: index) }
        // Select the new set so the details pane shows it.
        selection = made
    }

    /// Remove a chapter or a set.
    /// - Parameter path: what to remove.
    func remove(_ path: ChapterPath) {
        // A read-only set (and its chapters) cannot be removed.
        guard document.isEditable(path) else { return }
        // The name shown in Edit > Undo.
        let word = path.isEdition ? "Remove Chapter Set" : "Remove Chapter"
        // Remove it as one undo step.
        change(word) { $0.remove(path) }
        // Select the parent, or the set, so the selection is never left pointing at nothing.
        if let up = path.parent, document.exists(up) { selection = up } else if !path.isEdition { selection = ChapterPath(edition: path.edition) }
    }

    /// Rename a chapter or a set from the chapter list: only its main name changes, in ONE undo step (build 84, P16).
    /// Refused while the list is locked or the row is read-only.
    /// - Parameters:
    ///   - path: the chapter or set.
    ///   - text: the new main name.
    func rename(_ path: ChapterPath, to text: String) {
        // Nothing to do for a missing row, a locked list or a read-only row.
        guard !locked, document.exists(path), document.isEditable(path) else { return }
        // One undo step through the same path as the name boxes.
        change("Rename") { document in
            if path.isEdition { document.updateEdition(path.edition) { $0.names = ChapterListRules.renamed($0.names, to: text, newLanguage: ChapterLanguages.common.first?.code ?? "und") } }
            else { document.update(path) { $0.names = ChapterListRules.renamed($0.names, to: text, newLanguage: ChapterLanguages.common.first?.code ?? "und") } }
        }
    }

    /// Start editing a row's name in place in the chapter list (double-click or the Rename menu item).
    /// Does nothing for a row that cannot be edited.
    func beginRename(_ path: ChapterPath) {
        // Same rule as the details pane: not while locked or busy, and not for a read-only row.
        guard !locked, !busy, document.exists(path), document.isEditable(path) else { return }
        selection = path
        renaming = path
    }

    /// Remove several chapters in ONE undo step. In a plain list the gaps close and generated "Chapter N" names are
    /// counted again; an ordered or linked list is only cut (D-346, `ChapterListRules`).
    /// - Parameter paths: the chapters to remove (sets are not accepted here).
    func remove(chapters paths: [ChapterPath]) {
        // Nothing to do for an empty list, a set, or a path in a read-only set.
        guard !paths.isEmpty, paths.allSatisfy({ !$0.isEdition && document.isEditable($0) }) else { return }
        // One undo step for the whole removal.
        change(paths.count == 1 ? "Remove Chapter" : "Remove \(paths.count) Chapters") { $0.removeChapters(paths) }
        // Keep the selection on something that still exists: the first removed chapter's holder, or its set.
        if let first = paths.first, let up = first.parent {
            selection = document.exists(up) ? up : ChapterPath(edition: first.edition)
        }
    }

    /// Copy a chapter or a set next to itself.
    /// - Parameter path: what to duplicate.
    func duplicate(_ path: ChapterPath) {
        // Nothing was copied (the path points at nothing), so there is nothing to duplicate.
        guard let clip = document.copy(of: path) else { return }
        // A set is duplicated only when it can be edited. (`copy(of:)` already gives nil for a read-only set; this
        // keeps the rule visible here.) A same-file ordered set is duplicated and stays ordered (D-278).
        if path.isEdition, !document.editions[path.edition].readOnly {
            // Only a set clip fits here.
            guard case .edition(let clone) = clip else { return }
            // Insert the copy after the original.
            change("Duplicate Chapter Set") { $0.editions.insert(clone, at: path.edition + 1) }
            // Select the copy, which sits just after the original.
            selection = ChapterPath(edition: path.edition + 1)
        // A chapter: copy it into the same list.
        } else if case .chapter(let clone) = clip, let parent = path.parent, let position = path.chapter.last {
            // The chapter's list must be editable.
            guard document.isEditable(path) else { return }
            // Insert the copy just after the original.
            change("Duplicate Chapter") { $0.insert(clone, into: parent, at: position + 1) }
            // Select the copy, which sits just after the original.
            selection = parent.child(position + 1)
        }
    }

    /// Move a chapter set up or down.
    /// - Parameters:
    ///   - number: the set's position.
    ///   - step: how far (negative is up).
    func moveEdition(_ number: Int, by step: Int) {
        // The new position, set in the closure.
        var moved: Int?
        // One undo step; the closure returns the set's new position.
        change("Move Chapter Set") { moved = $0.moveEdition(number, by: step) }
        // Keep the selection on the set that moved.
        if let moved { selection = ChapterPath(edition: moved) }
    }

    /// Move a chapter up or down among its siblings. Only offered in an ordered set, where the order is the play order.
    /// - Parameters:
    ///   - path: the chapter.
    ///   - step: how far (negative is up).
    func moveChapter(_ path: ChapterPath, by step: Int) {
        // The new path, set in the closure.
        var moved: ChapterPath?
        // One undo step.
        change("Move Chapter") { moved = $0.moveChapter(path, by: step) }
        // Keep the selection on the chapter that moved.
        if let moved { selection = moved }
    }

    /// Whether a chapter can move by `step` (it is in an ordered, editable set and has a neighbour that way).
    func canMoveChapter(_ path: ChapterPath, by step: Int) -> Bool {
        // Only a chapter in an editable ordered set.
        guard !path.isEdition, document.isEditable(path), document.edition(path)?.ordered == true,
              // The second condition: the chapter needs a parent path and a position inside it, otherwise it cannot move.
              let parent = path.parent, let position = path.chapter.last else { return false }
        // The size of the list the chapter sits in.
        let count = parent.isEdition ? document.editions[path.edition].chapters.count : (document.chapter(at: parent)?.children.count ?? 0)
        // The place it would move to must exist.
        return (0..<count).contains(position + step)
    }

    /// Make one set the default (the one players use). Read-only sets are left as they are.
    /// - Parameter number: the set's position.
    func makeDefault(_ number: Int) {
        // One undo step for the whole change.
        change("Set Default Chapter Set") { document in
            // Visit every set the person may edit; read-only sets keep their flag.
            for index in document.editions.indices where !document.editions[index].readOnly {
                // True only for the chosen one.
                document.editions[index].isDefault = index == number
            }
        }
    }

    /// A copy of a chapter or set for pasting into another file.
    /// - Parameter path: what to copy.
    func clip(_ path: ChapterPath) -> ChapterClip? { document.copy(of: path) }

    /// Paste a copied chapter or set into this file (from another tab).
    /// - Parameter clip: what was copied.
    func receive(_ clip: ChapterClip) {
        // Where the pasted item landed, set by the closure.
        var placed: ChapterPath?
        // One undo step; `paste` returns the path of the pasted item.
        change("Paste Copied Chapters") { placed = $0.paste(clip) }
        // Select the pasted item so the person sees it.
        selection = placed
        // Remind the person that nothing is saved until Save.
        message = "Copied into \(name). Save this file to keep the copy."
        // An information message, not an error (no red colour).
        messageIsError = false
    }

    /// Give a chapter or set a new UID (used when two have the same UID).
    /// - Parameter path: the chapter or set.
    func newUID(_ path: ChapterPath) {
        // One undo step for the whole change.
        change("New UID") { document in
            // The UIDs already in use, so the new one cannot clash with them (UIDs must be unique in Matroska).
            var used = document.usedUIDs
            // A random one that is not in use.
            let value = ChapterDocument.newUID(avoiding: &used)
            // Store it in the set or the chapter.
            if path.isEdition { document.updateEdition(path.edition) { $0.uid = value } } else { document.update(path) { $0.uid = value } }
        }
    }

    // MARK: Fixes

    /// - Parameters:
    ///   - problem: the problem, which names the fix as text.
    ///   - player: the player model, needed for "snap to picture", or nil.
    /// Apply the safe fix a problem offers. Each is one undo step.
    func fix(_ problem: ChapterProblem, player: ChapterPlayerModel?) {
        // Needs a place and the name of a fix.
        guard let edition = problem.edition, let fix = problem.fix else { return }
        // The place the problem points at: the set and, if it has one, the chapter inside it.
        let path = ChapterPath(edition: edition, chapter: problem.path)
        // Each fix name is a string the helper puts in the problem.
        switch fix {
        case "remove-edition": // fix offered for an empty or unwanted set
            // Remove the empty or unwanted set.
            remove(ChapterPath(edition: edition))
        case "remove-picture": // fix offered for one unusable picture
            // Remove the picture of one chapter.
            removePicture(at: path)
        case "remove-pictures": // fix offered when every picture should go
            // Remove the pictures of every chapter.
            removeAllPictures()
        case "first-frames": // fix that makes pictures for chapters that have none
            // Get first pictures for the chapters that have none (a background task).
            Task { await firstFramesForOthers() }
        case "new-uid": // fix that replaces a duplicate or missing UID
            // Give the item a new unique UID.
            newUID(path)
        case "end-at-next-start": // fix that ends a chapter where the next one starts
            // Needs a chapter with a following sibling.
            guard let parent = path.parent, let position = path.chapter.last else { return }
            // The chapters that share a list with the one being fixed.
            let siblings = list(in: parent)
            // There must be a next one.
            guard siblings.indices.contains(position + 1) else { return }
            // The start of the next chapter; this chapter will end there.
            let next = siblings[position + 1].start
            // End this chapter where the next starts.
            change("End Where the Next Starts") { $0.update(path) { $0.end = next } }
        case "name-it": // fix that numbers an unnamed chapter
            // Needs a chapter, because a set has no position to number.
            guard let position = path.chapter.last else { return }
            // A default name from its position.
            let text = ChapterListRules.defaultName(number: position + 1, among: path.parent.map { list(in: $0) } ?? [])
            // One undo step for the whole change.
            change("Name Chapter") { document in
                // Change the chapter in place inside the copy of the list.
                document.update(path) { chapter in
                    // Give it the name, or replace the first name if it has names.
                    if chapter.names.isEmpty { chapter.names = [ChapterName(name: text, language: "und")] } else { chapter.names[0].name = text }
                }
            }
        case "fit-in-parent": // fix that squeezes a chapter inside its parent's range
            // Needs a parent that is a chapter (a top-level chapter has the set as its parent and cannot be fitted).
            guard let parentPath = path.parent, !parentPath.isEdition, let parent = document.chapter(at: parentPath) else { return }
            // The earliest start the child may have: the parent's start.
            let low = ns(parent.start)
            // The parent's end (may be nil).
            let high = parent.end.map { ns($0) }
            // One undo step for the whole change.
            change("Fit Inside Parent") { document in
                // Change the chapter in place inside the copy of the list.
                document.update(path) { chapter in
                    // Clamp the start into the parent: at least the parent's start, at most just before its end.
                    var start = min(max(ns(chapter.start), low), (high ?? ns(chapter.start)) - 1)
                    // And never below the parent's start.
                    start = max(start, low)
                    // Store the clamped start as exact nanoseconds.
                    chapter.start = .nanoseconds(start)
                    // Clamp the end so it does not pass the parent's end.
                    if let end = chapter.end, let high { chapter.end = .nanoseconds(min(ns(end), high)) }
                }
            }
        case "snap-to-frame": // fix that moves a time onto a picture boundary
            // Needs the chapter, the player and a picture at that time.
            guard let chapter = document.chapter(at: path), let player, let found = player.frame(atNanoseconds: ns(chapter.start)) else {
                // Tell the person why nothing happened; the picture list comes from the player.
                message = "Snapping needs the picture list, which is not available for this file."
                // An information message, not an error.
                messageIsError = false
                // Nothing was changed.
                return
            }
            // Set the start to that picture number.
            change("Snap to Picture") { $0.update(path) { $0.start = .frame(found.number) } }
        // A fix name this version does not know is ignored.
        default:
            // Leave the switch without doing anything.
            break
        }
    }

    // MARK: Bulk changes (done by the worker, so that the app and the worker agree)

    /// Run a bulk change in the helper and apply its answer.
    /// - Parameters:
    ///   - job: what to do (shift, stretch, rename and so on).
    ///   - name: the undo step's name.
    /// - Returns: nil when it worked, or a plain message when it did not.
    func runBulk(_ job: ChapterModifyJob, name: String) async -> String? {
        // Check the list first so the helper works on exact times. A list that still has errors is sent on purpose (a bulk change
        // can be the way to fix them); Save stays blocked while errors remain, so only a failed check stops this.
        guard let checked = await check() else { return "The list could not be checked first." }
        // Copy the job so the checked list can be put in.
        var request = job
        // Send the checked list, so the helper does its arithmetic on exact times.
        request.document = checked.document
        // Errors are turned into text below.
        do {
            // Ask the helper to do the change (so the app and the helper agree on the arithmetic).
            let reply: ChapterModifyReply = try await ChapterWorker.call(ChapterModifyReply.self, script: script,
                                                                        mode: "--modify-chapters", job: request, owner: self)
            // The list after the helper's change.
            var changed = reply.document
            // Put the chapters back in start-time order, because a shift or stretch can change the order.
            changed.sortByTime { $0.knownNanoseconds }
            // Show it as one undo step.
            set(changed, name: name)
            // A notice from the helper (such as "times were rounded instead") goes in the status line, as information not as an error.
            if let notice = reply.notice, !notice.isEmpty { message = notice; messageIsError = false }
            // nil tells the caller there was no failure to report.
            return nil
        // The helper's failure is returned as text for the caller to show; nothing was changed.
        } catch {
            // Hand the plain message back to the caller to show.
            return error.localizedDescription
        }
    }

    // MARK: Import and export

    /// Replace the list, or add the imported sets as new ones (not for formats that hold one set).
    /// - Parameters:
    ///   - imported: the list read from the file.
    ///   - adding: true to add the imported sets, false to replace everything.
    func importDocument(_ imported: ChapterDocument, adding: Bool) {
        // Add mode: the imported sets are appended to the existing ones.
        if adding {
            // A copy, so the caller's value is not changed.
            var added = imported
            // Give every set and chapter a UID if it has none.
            added.fillUIDs()
            // One undo step for the whole import.
            change("Import Chapters") { document in
                // The UIDs already in the list; imported sets must not reuse them.
                var used = document.usedUIDs
                // Go through each imported set (`var` so its fields can be changed).
                for var edition in added.editions {
                    // Imported sets are never the default, so the existing default stays.
                    edition.isDefault = false
                    // Give a new UID when the imported one is missing or already used; otherwise keep it.
                    if edition.uid == 0 || used.contains(edition.uid) { edition.uid = ChapterDocument.newUID(avoiding: &used) } else { used.insert(edition.uid) }
                    // Append the set to the list.
                    document.editions.append(edition)
                }
                // If nothing is default, make the first set the default.
                if !document.editions.contains(where: { $0.isDefault }), !document.editions.isEmpty { document.editions[0].isDefault = true }
            }
        // Replace mode: the imported list replaces everything.
        } else {
            // A copy, so the caller's value is not changed.
            var replacement = imported
            // Give every set and chapter without a UID a fresh one.
            replacement.fillUIDs()
            // Replace the whole list as one undo step.
            set(replacement, name: "Import Chapters")
        }
        // Select the first set so the details pane has something to show.
        selection = document.editions.isEmpty ? nil : ChapterPath(edition: 0)
    }

    /// Import chapters from a chapter file (such as a text or XML file) with the helper.
    /// - Parameters:
    ///   - path: the file.
    ///   - kind: its format name, or nil to let the helper decide.
    ///   - adding: add or replace.
    /// - Returns: nil on success, or a plain message.
    func importFile(path: String, kind: String?, adding: Bool) async -> String? {
        // Show the busy state while the helper works.
        busy = true
        // Clear the busy state on every exit, success or failure.
        defer { busy = false }
        // Errors are turned into text below.
        do {
            // The job; "und" is the language to give names that have none.
            let job = ChapterImportJob(path: path, kind: kind, language: "und")
            // Ask the helper to read the chapter file and return a list.
            let reply: ChapterImportReply = try await ChapterWorker.call(ChapterImportReply.self, script: script,
                                                                         mode: "--import-chapters", job: job, owner: self)
            // Add or replace the list with what was read.
            importDocument(reply.document, adding: adding)
            // nil tells the caller it worked.
            return nil
        // The helper's failure is returned as text for the caller to show.
        } catch {
            // Hand the plain message back to the caller to show.
            return error.localizedDescription
        }
    }

    /// Import the chapters of another media file.
    /// - Parameters:
    ///   - url: the other file.
    ///   - adding: add or replace.
    /// - Returns: nil on success, or a plain message.
    func importFromOtherFile(_ url: URL, adding: Bool) async -> String? {
        // Show the busy state while the helper works.
        busy = true
        // Clear the busy state on every exit, success or failure.
        defer { busy = false }
        // Errors are turned into text below.
        do {
            // Read the other file's chapters with the same helper command as for the main file.
            let reply = try await ChapterWorker.read(script: script, path: url.path, pictureFolder: pictureFolder, owner: self)
            // Add or replace the list with what was read.
            importDocument(reply.document, adding: adding)
            // nil tells the caller it worked.
            return nil
        // The helper's failure is returned as text for the caller to show.
        } catch {
            // Hand the plain message back to the caller to show.
            return error.localizedDescription
        }
    }

    /// Write the list to a new file in a scratch folder, then move it to `destination`.
    /// - Parameters:
    ///   - kind: the export format name.
    ///   - destination: where the file should end up.
    /// - Returns: nil on success, or a plain message.
    /// Side effects: makes and removes a folder in the temporary directory; creates or replaces the destination file.
    func export(kind: String, to destination: URL) async -> String? {
        // Check the list first so the helper writes exact times.
        guard let checked = await check() else { return "The list could not be checked first." }
        // A folder with a unique name in the temporary folder.
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("chapters-\(UUID().uuidString)", isDirectory: true)
        // Errors are turned into text below.
        do {
            // Make the scratch folder; intermediate folders are created if needed.
            try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true)
            // Remove the scratch folder when this block ends.
            defer { try? FileManager.default.removeItem(at: scratch) }
            // The helper's output file inside it.
            let written = scratch.appendingPathComponent("chapters")
            // The job: checked list, format and file.
            let job = ChapterExportJob(document: checked.document, kind: kind, path: written.path)
            // Ask the helper to write the file; the reply is not needed.
            let _: ChapterExportReply = try await ChapterWorker.call(ChapterExportReply.self, script: script,
                                                                    mode: "--export-chapters", job: job, owner: self)
            // A file already at the destination is replaced as one safe step.
            if FileManager.default.fileExists(atPath: destination.path) {
                // `replaceItemAt` swaps the file in place so a failure does not lose the old one.
                _ = try FileManager.default.replaceItemAt(destination, withItemAt: written)
            } else {
                // Otherwise move the file into place.
                try FileManager.default.moveItem(at: written, to: destination)
            }
            // nil tells the caller it worked.
            return nil
        // The helper's failure is returned as text for the caller to show.
        } catch {
            // Hand the plain message back to the caller to show.
            return error.localizedDescription
        }
    }

    // MARK: Saving

    /// Whether the "Some chapter details would not be kept" box must be shown (D-347): when something is lost and not
    /// every lost item is cosmetic. Which items are cosmetic is `LossNotice.onlyCosmetic`, unchanged; an item with an
    /// unknown severity word counts as a playback loss there, so it still shows the box.
    /// - Parameter losses: the items the check listed.
    /// - Returns: true to show the box; false to go on straight away (nothing lost, or only cosmetic items).
    static func needsLossBox(_ losses: [LossItem]) -> Bool { !losses.isEmpty && !LossNotice.onlyCosmetic(losses) }

    /// The same decision for a particular purpose. Saving in place (replacing the file, `.replaceFile`) always asks when anything
    /// at all would be left out, because the old file goes to the Trash (D-113, D-347 scopes the cosmetic skip to Use These Chapters).
    static func needsLossBox(_ losses: [LossItem], purpose: ChapterPurpose) -> Bool {
        purpose == .replaceFile ? !losses.isEmpty : needsLossBox(losses)
    }

    /// Check the list for the output, and show what it cannot hold. True when the person goes on.
    /// - Parameter goOnTitle: the label of the button that goes on if some details would be lost.
    /// - Returns: the checked reply, or nil when the person should not go on (errors, cancelled, or the list changed).
    /// Side effects: holds the lock while it runs; may show a dialog.
    func approve(goOnTitle: String) async -> ChapterCheckReply? {
        // Hold the lock so the list cannot change during the check.
        lock("checking the chapters of \(source.lastPathComponent) before they are used")
        // Release the lock on every exit, including each early return below.
        defer { unlock() }
        // Remember the list as it was.
        let before = document
        // A check that could not run stops everything.
        guard let reply = await check() else {
            // Say why nothing was saved, keeping any message the check left.
            message = "The chapters could not be checked, so nothing was saved. \(message)"
            // Show the message in the error colour.
            messageIsError = true
            // nil tells the caller not to go on.
            return nil
        }
        // Errors in the list must be fixed first.
        if reply.hasErrors {
            // The checks pane lists the errors; point the person there.
            message = "Fix the errors in the list of checks before saving."
            // Show the message in the error colour.
            messageIsError = true
            // nil tells the caller not to go on.
            return nil
        }
        // If the format cannot hold some details, ask the person, unless every one is only cosmetic (D-347); those stay listed in the checks.
        if Self.needsLossBox(reply.losses, purpose: purpose) {
            // The wording depends on whether the original file would be replaced or a new file made.
            let what = purpose == .replaceFile ? "This file's format" : "The new file's format"
            // A dialog (defined elsewhere) that lists what would be lost and asks whether to go on.
            let answer = LossDialog.ask(
                title: "Some chapter details would not be kept",
                message: "\(what) (\(ChapterOutput.marksName(output))) cannot hold everything in this list. The details below are left out. "
                    + (purpose == .replaceFile ? "The old file goes to the Trash, so it would hold the only copy of them." : "Your edited list stays in the editor."),
                items: reply.losses, headings: [:], proceedTitle: goOnTitle, switchTitle: nil, rememberOffered: false)
            // Anything but "go on" ends the operation.
            guard answer.answer == .proceed else { return nil }
        }
        // Nothing can change the list while it is locked, so the reply is for the list as it stands now.
        // Check that the checked list matches the working copy.
        guard document.takingTimes(from: reply.document) != nil || document == before else {
            // Tell the person nothing was done and that trying again is safe.
            message = "The chapters changed while they were being checked, so nothing was done. Try again."
            // Show the message in the error colour.
            messageIsError = true
            // nil tells the caller not to go on.
            return nil
        }
        // Go on with the checked reply.
        return reply
    }

    /// Asks the person to agree to replacing the file. A test sets this so that no window opens; nil asks in a window.
    // Set by a test; nil means a real window asks.
    var confirmReplace: (() -> Bool)?

    /// Replace the file with a copy that has these chapters, after the person agrees.
    func save() async -> Bool {
        // Only an in-place edit of a file that has been read can be saved.
        guard purpose == .replaceFile, let info else { return false }
        // A job in the queue that reads this file would find it replaced: refuse before anything is asked or changed.
        if let words = queueClash?(source) {
            // Say why, in the error colour; nothing is saved and the file is untouched.
            message = words
            // Show it as an error.
            messageIsError = true
            // Nothing was saved.
            return false
        }
        // Locked from the first check to the end: the list sent is the list kept, and nothing typed meanwhile is lost.
        // Hold the lock for the whole save.
        lock("saving the chapters of \(source.lastPathComponent)")
        // Release the lock on every exit, including each early return below.
        defer { unlock() }
        // Check the list and ask about losses.
        guard let reply = await approve(goOnTitle: "Continue") else { return false }
        // Set below: true when the person agrees to replace the file.
        let agreed: Bool
        // A test can supply the answer so that no window opens.
        if let confirmReplace {
            // Use the test's answer.
            agreed = confirmReplace()
        } else {
            // Otherwise ask in a real window.
            let alert = NSAlert()
            // The alert's headline.
            alert.messageText = "Replace the original file?"
            // The alert's body: says what is replaced and that the original goes to the Trash, not deleted.
            alert.informativeText = "The chapters are saved in a copy of \(source.lastPathComponent), which is checked and then takes its place. "
                // The second string of the `+` concatenation: the original goes to the Trash and the media itself is untouched.
                + "The original moves to the system Trash. The sound and pictures are not changed."
            // The warning icon marks this as a serious step.
            alert.alertStyle = .warning
            // The first button is the safe one.
            alert.addButton(withTitle: "Cancel")
            // The second button is marked as a destructive action.
            alert.addButton(withTitle: "Replace Original").hasDestructiveAction = true
            // True only for the second button.
            agreed = alert.runModal() == .alertSecondButtonReturn
        }
        // Leave without changing anything unless the person agreed.
        guard agreed else { return false }
        // Show the busy state while the helper saves.
        busy = true
        // Tell the person what is happening, since a save can take a while.
        message = "Saving the chapters in a checked copy…"
        // An information message, not an error.
        messageIsError = false
        // Clear the busy state on every exit.
        defer { busy = false }
        // The list as it was when the save started.
        let atSave = document
        // Errors from the helper are caught below.
        do {
            // The job: file, checked list, file identity, and the settings.
            let job = ChapterSaveJob(source: source.path, document: reply.document, revision: info.revision, replaceOriginal: true,
                                     pictureFolder: pictureFolder.path, automaticPictures: makesPictures,
                                     agreedTagLoss: reply.tagLost)
            // Ask the helper to save; the reply is not needed.
            let _: ChapterSaveReply = try await ChapterWorker.call(ChapterSaveReply.self, script: script,
                                                                   mode: "--save-chapters", job: job, owner: self)
        // A failed save leaves the file unchanged.
        } catch {
            // Say that nothing was saved and that the original file is untouched.
            message = "Not saved: \(error.localizedDescription) The file is unchanged."
            // Show the message in the error colour.
            messageIsError = true
            // Tell the caller the save did not happen.
            return false
        }
        // The file is saved. Read it again; if the list in the window is no longer the one that was sent (it should not
        // be possible while locked), keep the window's list rather than replace it.
        // True when the list changed during the save.
        let newer = document != atSave
        // The saved file is now the baseline, so old undo steps are dropped.
        if !newer { undoManager.removeAllActions(withTarget: self) }
        // Read the new file so the window matches what is on disk; keep the person's edits if they changed things meanwhile.
        await load(keepingEdits: newer, afterSave: true)
        // A failed re-read was already explained.
        if messageIsError { return true }
        // Say it is saved and where the old file went; add a note when edits made meanwhile are not saved yet.
        message = newer ? "Saved. The changes made while saving are kept in the window and are not saved yet. The previous file is in the Trash."
                        // The false branch of the ternary: the plain "Saved" sentence when nothing changed during the save.
                        : "Saved. The previous file is in the Trash."
        // An information message, not an error.
        messageIsError = false
        // Tell the caller the save worked.
        return true
    }
}

// MARK: - Changes the views make to one chapter

/// Helper methods the views use to read and change one chapter or set.
extension ChapterSession {
    /// - Parameters:
    ///   - path: the chapter.
    ///   - name: the undo step's name.
    ///   - group: the typing group.
    /// - Returns: a `Binding` (a two-way link SwiftUI uses; https://developer.apple.com/documentation/swiftui/binding).
    /// A binding to one chapter, for the details pane. Every change is an undo step; quick changes of one field join.
    func chapterBinding(_ path: ChapterPath, _ name: String, group: String? = nil) -> Binding<Chapter> {
        // Reading gives the chapter, or an empty one if it has gone.
        Binding(get: { self.document.chapter(at: path) ?? Chapter() },
                // Writing changes the list through `change` so it is one undo step.
                set: { new in self.change(name, group: group) { $0.update(path) { $0 = new } } })
    }

    /// A binding to the names of a chapter or a set.
    /// - Parameter path: the chapter or set.
    /// A binding to the names of a chapter or a set.
    func namesBinding(_ path: ChapterPath) -> Binding<[ChapterName]> {
        // A group key so typing in one name list joins into one undo step.
        let key = "names:\(path.id)"
        // Build the binding from a getter and a setter.
        return Binding(
            // Read the names of a set or a chapter.
            get: { path.isEdition ? (self.document.edition(path)?.names ?? []) : (self.document.chapter(at: path)?.names ?? []) },
            // The setter runs when a view changes the names.
            set: { new in
                // One undo step; the group key joins quick edits of the same names.
                self.change("Edit Names", group: key) { document in
                    // Store in the set or the chapter.
                    if path.isEdition { document.updateEdition(path.edition) { $0.names = new } } else { document.update(path) { $0.names = new } }
                }
            })
    }

    /// Change the start and/or end of a chapter, and keep the list in time order.
    /// - Parameters:
    ///   - path: the chapter.
    ///   - start: a new start, or nil to leave it.
    ///   - end: a new end; nil leaves it, `.some(nil)` removes it.
    ///   - name: the undo step's name.
    func setTimes(_ path: ChapterPath, start: ChapterTime? = nil, end: ChapterTime?? = nil, name: String) {
        // The UID, so the chapter can be found again after sorting.
        let uid = document.chapter(at: path)?.uid
        // An automatic picture means "the frame where this chapter starts", so it is stale once the start moves (#541). With the
        // pictures on for THIS file (`makesPictures`, the per-file switch else the setting), the save takes it again at the new start, so it is dropped here and the person is told. A picture
        // the person chose (any other origin) is never touched, and with pictures off for this file nothing is dropped (nothing would re-take it).
        var droppedAutomatic = false
        if let start, let old = document.chapter(at: path), old.picture?.origin == "automatic", makesPictures,
           hasVideo, holdsPictures {
            // Moved only when the new start is a different time (both known), or the times cannot be compared.
            let before = knownNs(old.start), after = knownNs(start)
            droppedAutomatic = (before != nil && after != nil) ? before != after : old.start != start
        }
        // Changes to the same chapter's time join.
        change(name, group: "time:\(path.id)") { document in
            // Change the chapter in place inside the copy of the list.
            document.update(path) { chapter in
                // The stale automatic picture goes in the same undo step as the move.
                if droppedAutomatic { chapter.picture = nil }
                // Only change the start when a new one was given.
                if let start { chapter.start = start }
                // Set the end if given (the double optional lets `nil` clear it).
                if let end { chapter.end = end }
            }
            // Keep the list in time order.
            document.sortByTime { self.knownNs($0) }
        }
        // Follow the chapter to its new place.
        if let uid, let moved = document.path(ofChapter: uid) {
            selection = moved
            // Say plainly what happened to the picture, so the empty picture box is not a surprise.
            if droppedAutomatic, document.chapter(at: moved)?.picture == nil {
                message = "The automatic picture of this chapter was taken away because its start moved. A new one is taken at the new start when the file is saved."
                messageIsError = false
            }
        }
    }

    /// Whether the chapter or set can be edited.
    func isEditable(_ path: ChapterPath) -> Bool { document.isEditable(path) }

    /// The words VoiceOver reads for a row: one sentence.
    /// The words VoiceOver reads for a row: one sentence.
    /// - Parameter path: the row.
    func spoken(_ path: ChapterPath) -> String {
        // A chapter set: its sentence has the position, name and flags.
        if path.isEdition {
            // A path that points at nothing gives no text.
            guard let edition = document.edition(path) else { return "" }
            // Start the sentence with "Chapter set N of M" and the name.
            var parts = ["Chapter set \(path.edition + 1) of \(document.editions.count)",
                         edition.firstName.isEmpty ? "no name" : edition.firstName]
            // Add each flag that is set.
            if edition.isDefault { parts.append("default") }
            if edition.hidden { parts.append("hidden") } // add "hidden" for a set that players do not list
            if edition.ordered { parts.append("ordered") } // add "ordered" for a set that plays its chapters in order
            if edition.readOnly { parts.append("cannot be edited") } // add "cannot be edited" for a read-only set
            // End with how many chapters it holds.
            parts.append("\(edition.chapters.count) chapters")
            // One sentence, parts separated by commas, which VoiceOver reads well.
            return parts.joined(separator: ", ")
        }
        // A chapter needs a parent to say its position among its siblings.
        guard let chapter = document.chapter(at: path), let parent = path.parent else { return "" }
        // The size of the list it is in.
        let count = (parent.isEdition ? document.edition(parent)?.chapters.count : document.chapter(at: parent)?.children.count) ?? 0
        // Positions are spoken from 1, but the model counts from 0.
        let position = (path.chapter.last ?? 0) + 1
        // "Chapter" at the top level, "Sub-chapter" below.
        var parts = ["\(path.depth == 1 ? "Chapter" : "Sub-chapter") \(position) of \(count)",
                     chapter.firstName.isEmpty ? "no name" : chapter.firstName, "starts \(timeText(chapter.start))"]
        // Add the end time if any.
        if let end = chapter.end { parts.append("ends \(timeText(end))") }
        // Add "hidden" when the chapter is hidden.
        if chapter.hidden { parts.append("hidden") }
        if !chapter.enabled { parts.append("disabled") } // add "disabled" for a chapter switched off in the list
        // Say if something would be left out.
        if let mark = ChapterOutput.leftOut(document, path, output: output) { parts.append(mark) }
        // One sentence, parts separated by commas.
        return parts.joined(separator: ", ")
    }

    /// The flags of a row as text for the tree.
    /// - Parameter path: the row.
    func flags(_ path: ChapterPath) -> String {
        // A chapter set: only flags that are on are listed.
        if path.isEdition {
            // A path that points at nothing has no flags.
            guard let edition = document.edition(path) else { return "" }
            // The flags that are set, joined with commas.
            return [edition.isDefault ? "Default" : nil, edition.hidden ? "Hidden" : nil, edition.ordered ? "Ordered" : nil,
                    edition.readOnly ? "Read-only" : nil].compactMap { $0 }.joined(separator: ", ")
        }
        // A chapter: only flags that are on are listed.
        guard let chapter = document.chapter(at: path) else { return "" }
        // "Hidden" and "Disabled" are the flags a chapter can have.
        return [chapter.hidden ? "Hidden" : nil, chapter.enabled ? nil : "Disabled"].compactMap { $0 }.joined(separator: ", ")
    }

    /// The name shown for a row, with a default when it has none.
    /// - Parameter path: the row.
    func displayName(_ path: ChapterPath) -> String {
        // A chapter set: use its first name, or "Chapter set N" when it has none.
        if path.isEdition {
            // The first name or empty text.
            let name = document.edition(path)?.firstName ?? ""
            // Show a numbered default when the set has no name.
            return name.isEmpty ? "Chapter set \(path.edition + 1)" : name
        }
        // A chapter: use its first name.
        let name = document.chapter(at: path)?.firstName ?? ""
        // Show "(no name)" so an empty row is not blank.
        return name.isEmpty ? "(no name)" : name
    }
}

// MARK: - The window's model

/// The model for the whole window.
/// Holds the files open in the editor (one tab each, so a chapter can be copied to another file) and the one player.
@MainActor
// MainActor keeps all use on the main thread; `ObservableObject` lets views refresh.
/// Holds the open editor tabs and the one shared player; it is created once per editor window.
final class ChapterEditorModel: ObservableObject {
    // What the editor was opened for.
    let target: ChapterTarget
    // The one player for the window.
    let player = ChapterPlayerModel()
    // The open tabs, one session per file. Changes redraw the tab bar.
    @Published private(set) var sessions: [ChapterSession] = []
    // The id of the shown tab.
    @Published var activeID: UUID?
    /// Every file saved with new chapters in this window, in the order they were saved, each once.
    // Every file saved from this window, in order, each once.
    private(set) var savedFiles: [URL] = []

    /// The editors that are open, so that quitting the app can ask about unsaved chapter changes. Held weakly.
    // Weak references to every open editor.
    private static var open: [WeakEditor] = []
    // A holder that does not keep the model alive.
    /// A holder whose reference to an editor is weak, so the list of open editors never keeps a closed one alive.
    private final class WeakEditor { weak var model: ChapterEditorModel?; init(_ model: ChapterEditorModel) { self.model = model } }

    /// What quitting would lose or interrupt: chapter changes not saved, and what is running that matters (`saving`: a save or
    /// a check before the list is used, said in words, nil when there is none). A read in progress is not work: it only
    /// reads, so quitting stops it.
    // Called when the app wants to quit.
    /// True when any open editor has unsaved changes or a save running, with the save described in words.
    static var unsavedWork: (dirty: Bool, saving: String?) {
        // Forget editors that have been closed (their weak reference is now nil).
        open.removeAll { $0.model == nil }
        // The editors that are still open.
        let models = open.compactMap(\.model)
        // Unsaved changes in any editor, and the first running save or check described in words.
        return (models.contains { $0.anyDirty }, models.compactMap(\.lockedWhat).first)
    }

    /// Stop everything the helper is doing for any open editor and wait a moment for it to end.
    // Wait up to 5 seconds for helpers to finish.
    /// Stops every helper run of every tab, waiting up to five seconds; used when the app quits.
    static func stopWorkers() { ChapterWorker.stopAll(waitingUpTo: 5) }

    /// Create the model for one chapter job. The first tab is the target's own file, the model registers itself
    /// (weakly) in the list of open editors so that quitting can ask about unsaved work (see `unsavedWork`), and the
    /// time resolver is wired to the player. It does not read the file: `start()` does that.
    /// - Parameter target: what to edit.
    init(target: ChapterTarget) {
        // Keep the target.
        self.target = target
        // Register so the quit check can find this editor (held weakly).
        Self.open.append(WeakEditor(self))
        // The first tab is the file the editor was opened for.
        let first = ChapterSession(source: target.source, purpose: target.purpose, script: target.script, starting: target.existing, blankMemory: target.blankMemory)
        // The per-file picture choice made earlier for this file.
        first.pictureChoice = target.pictureChoice
        // Save asks the queue (see `queueClash`).
        first.queueClash = target.queueClash
        // Start with only that tab.
        sessions = [first]
        // Make it the shown tab.
        activeID = first.id
        // Give it a time resolver that uses the player.
        wire(first)
    }

    // The shown tab, or the first as a fallback.
    var active: ChapterSession { sessions.first { $0.id == activeID } ?? sessions[0] }
    // True when any tab has unsaved changes.
    var anyDirty: Bool { sessions.contains { $0.dirty } }
    /// True while any file is being saved, or checked for use: the window must not be closed then.
    // True when any tab is busy or locked.
    var anyBusy: Bool { sessions.contains { $0.busy || $0.locked } }
    /// True only while a save, or the check before using the list, is running: the window must not be closed then.
    // True when any tab is locked.
    var anyLocked: Bool { sessions.contains { $0.locked } }
    /// What the save or check is doing, in words, or nil.
    // The reason the first locked tab gives, or "saving chapters" if it gave none.
    var lockedWhat: String? { sessions.first { $0.locked }.map { $0.lockReason.isEmpty ? "saving chapters" : $0.lockReason } }
    /// Stop the reads and imports that are running (never a save).
    // Ask every tab to stop a read that is running.
    /// Asks every tab to stop a read or import that is running.
    func stopReads() { sessions.forEach { $0.stopReading() } }

    /// Let a session turn a picture number into a time using the player, when the player shows that session's file.
    /// - Parameter session: the session.
    private func wire(_ session: ChapterSession) {
        // The file this session reads, kept so the closure below does not hold the session.
        let source = session.source
        // Weak self so the closure does not keep the model alive.
        session.timeResolver = { [weak self] time in
            // An exact time needs no player.
            if let known = time.knownNanoseconds { return known }
            // A picture number needs the player showing the same file.
            if case .frame(let number) = time, let player = self?.player, player.source == source {
                // Ask the player for the time of that picture number.
                return player.nanoseconds(ofFrame: number)
            }
            // The time cannot be worked out yet.
            return nil
        }
    }

    /// Read the first file and show it in the player.
    func start() async {
        // Read the first file's chapters.
        await active.load()
        // Then show the file in the player.
        activate(active)
    }

    /// Make a tab the shown one and load the file into the player if needed.
    /// - Parameter session: the tab.
    func activate(_ session: ChapterSession) {
        // Make this the shown tab.
        activeID = session.id
        // Needs the facts and a different file.
        guard let info = session.info, player.source != session.source else { return }
        // Give the player the file, whether it has video and how long it is.
        // The player's readout follows the output's decimal places (D-235).
        player.output = session.output
        player.load(session.source, hasVideo: info.hasVideo, durationNanoseconds: info.duration) // loads the file into the shared player
    }

    /// The player's position, when it is showing this session's file.
    /// - Parameter session: the tab.
    /// - Returns: the position, or nil.
    func playerPosition(for session: ChapterSession) -> Int64? {
        // Only when the player has this file.
        player.source == session.source ? player.positionNanoseconds : nil
    }

    /// Ask the person to choose another file and open it in a tab.
    func openAnother() {
        // A standard file-open dialog (https://developer.apple.com/documentation/appkit/nsopenpanel).
        let panel = NSOpenPanel()
        // The dialog's title says what the file is for.
        panel.title = "Choose a file whose chapters you want to edit or copy from"
        // One file at a time.
        panel.allowsMultipleSelection = false
        // Folders cannot be chosen, only files.
        panel.canChooseDirectories = false
        // Show it and wait; leave on cancel.
        guard panel.runModal() == .OK, let url = panel.url else { return }
        // Open the chosen file in a tab.
        openSession(at: url)
    }

    /// Open `url` in a tab of its own, or go to its tab when it is open already.
    /// - Parameter url: the file.
    func openSession(at url: URL) {
        // Go to its tab if open.
        if let found = sessions.first(where: { $0.source == url }) { activate(found); return }
        // A new tab for the file: edited in place and using the same helper script.
        let session = ChapterSession(source: url, purpose: .replaceFile, script: target.script)
        // Save asks the queue, for this tab's file (see `queueClash`).
        session.queueClash = target.queueClash
        // Give it a time resolver that uses the player.
        wire(session)
        // Add the tab to the window.
        sessions.append(session)
        // Read in the background; weak references so closing the tab ends it.
        Task { [weak self, weak session] in
            // The tab may have been dropped while the task was waiting to start.
            guard let session else { return }
            // Read the file's chapters.
            await session.load()
            // The tab may have been closed meanwhile.
            guard let self, sessions.contains(where: { $0.id == session.id }) else { return }
            // Show the tab; an unreadable file is shown too, so its error message is visible.
            if session.loaded { activate(session) } else { activeID = session.id }
        }
    }

    /// Close a tab. Its undo list goes with it. Nothing closes while the file is being saved; a tab that is only reading closes and ends the read. `askFirst` is false only
    /// in tests, which have no window to show the question in.
    /// - Parameters:
    ///   - session: the tab.
    ///   - askFirst: false only in tests.
    func close(_ session: ChapterSession, askFirst: Bool = true) {
        // The first tab cannot be closed, nor one that is saving.
        guard sessions.count > 1, session.id != sessions.first?.id, !session.locked else { return }
        // Ask when there are unsaved changes.
        if session.dirty && askFirst {
            // A standard alert dialog (https://developer.apple.com/documentation/appkit/nsalert).
            let alert = NSAlert()
            // The alert's headline names the file.
            alert.messageText = "Close \(session.name) without saving?"
            // The alert's body says what is lost.
            alert.informativeText = "Its chapter changes are lost."
            // The first button is the safe one.
            alert.addButton(withTitle: "Cancel")
            // The second button is marked destructive so it is drawn as a warning.
            alert.addButton(withTitle: "Close Without Saving").hasDestructiveAction = true
            // Stop unless the second button was chosen.
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        session.stopReading()   // a read still running for this tab ends with it
        // Remove the undo steps that target this session.
        session.undoManager.removeAllActions(withTarget: session)
        // Remove every other undo step in this session's own manager.
        session.undoManager.removeAllActions()
        // Remove the tab; its session is then freed.
        sessions.removeAll { $0.id == session.id }
        // Show the first tab so the window is never left without a shown file.
        if let first = sessions.first { activate(first) }
    }

    /// The editor is going away: no tab keeps an undo step.
    /// Called when the window closes.
    func shutdown() {
        // Unregister, and drop any editors that have already gone.
        Self.open.removeAll { $0.model === self || $0.model == nil }
        // Stop reads still running.
        stopReads()
        // Go through every tab.
        for session in sessions {
            // Remove the undo steps that target the session.
            session.undoManager.removeAllActions(withTarget: session)
            // Remove every other undo step.
            session.undoManager.removeAllActions()
        }
        // Close the player so it releases the file.
        player.close()
    }

    /// Copy a chapter from one tab to another.
    /// - Parameters:
    ///   - path: what to copy.
    ///   - session: where from.
    ///   - other: where to.
    func copy(_ path: ChapterPath, from session: ChapterSession, to other: ChapterSession) {
        // Needs something to copy and an unlocked destination.
        guard let clip = session.clip(path), !other.locked else { return }
        // Paste into the other file; the paste is one undo step there.
        other.receive(clip)
        // Show the file that received the copy.
        activate(other)
    }

    /// Remember that a tab's file was saved (each once).
    /// - Parameter session: the tab.
    func noteSaved(_ session: ChapterSession) { if !savedFiles.contains(session.source) { savedFiles.append(session.source) } }

    // MARK: Player actions

    /// The player buttons for a tab.
    /// - Parameter session: the tab.
    /// - Returns: closures and flags the player view uses.
    func actions(for session: ChapterSession) -> ChapterPlayerActions {
        // The selected row, or nil.
        let selected = session.selection
        // True when it is an editable chapter.
        let editableChapter = selected.map { !$0.isEdition && session.isEditable($0) } ?? false
        // Build the set of actions the player controls use.
        return ChapterPlayerActions(
            // Set the start from the player.
            setStart: { [weak self, weak session] in
                // Needs a selected chapter and a time.
                guard let self, let session, let path = session.selection, !path.isEdition, let time = self.player.startTime() else { return }
                // Set the start as one undo step.
                session.setTimes(path, start: time, name: "Set Chapter Start")
            },
            // Set the end from the player.
            setEnd: { [weak self, weak session] in
                // Needs a selected chapter and a time.
                guard let self, let session, let path = session.selection, !path.isEdition, let time = self.player.endTime() else { return }
                // Set the end as one undo step; `.some(time)` sets it (a plain nil would mean "leave alone").
                session.setTimes(path, end: .some(time), name: "Set Chapter End")
            },
            // Add a chapter at the player.
            addHere: { [weak self, weak session] in
                // Both the model and the session may have gone while the button waited.
                guard let self, let session else { return }
                // Add a chapter at the player's current position (nil when the player shows another file).
                session.addAtPlayer(self.player.startTime())
            },
            // Go to the chapter's start: move the player to the selected chapter's start time.
            goToStart: { [weak self, weak session] in
                // Needs a selected chapter that still exists.
                guard let self, let session, let path = session.selection, let chapter = session.document.chapter(at: path) else { return }
                // Seek the player to the chapter's start, converting a picture number to nanoseconds if needed.
                self.player.seek(toNanoseconds: session.ns(chapter.start))
            },
            // Use the picture the player is showing as the selected chapter's picture.
            usePicture: { [weak self, weak session] in
                // Both the model and the session may have gone while the button waited.
                guard let self, let session else { return }
                // Do the work in the model, which knows the player.
                self.useShownFrame(session)
            },
            // Whether a start or end can be set.
            canSet: editableChapter && !session.locked && !session.busy,
            // Whether a chapter can be added.
            canAdd: session.loaded && !session.locked && !session.busy,
            // The go-to button needs a chapter, not a set, to be selected.
            canGo: selected.map { !$0.isEdition } ?? false,
            // The picture button needs a loaded video file, no save or check running, and no picture already being made.
            canPicture: session.hasVideo && session.loaded && !session.locked && !session.busy && !session.picturesWorking)
    }

    /// Take the picture shown in the player as the picture of the chapter that holds its time (plan section 4.3): the
    /// selected chapter when the time lies inside it, otherwise the top-level chapter that holds it.
    /// - Parameter session: the tab.
    func useShownFrame(_ session: ChapterSession) {
        // Needs video, no picture work, and the player on this file.
        guard session.hasVideo, !session.picturesWorking, player.source == session.source,
              // The player must show a picture number.
              case .frame(let number)? = player.startTime(),
              // The picture's time in nanoseconds, from the player's table.
              let time = player.nanoseconds(ofFrame: number) else { return }
        // Find the chapter that holds the time.
        guard let target = session.document.pictureTarget(atNanoseconds: time, selected: session.selection,
                                                          endOfFile: session.info?.duration) else {
            // Say why nothing was set, so the person is not left wondering.
            session.message = "No chapter holds the shown picture, so no picture was set."
            // Show the message in the error colour.
            session.messageIsError = true
            // Nothing was changed.
            return
        }
        // Grab the picture in the background.
        Task { await session.grabPicture(frame: number, for: target) }
    }

    /// Marks on the slider: every chapter start of the active file.
    /// - Parameter session: the tab.
    /// - Returns: the start times in nanoseconds.
    func marks(for session: ChapterSession) -> [Int64] {
        // For each path: sets give nil (they have no start) and chapters give their start; compactMap drops the nils.
        session.document.allPaths.compactMap { path in
            // Sets give nil and are dropped.
            path.isEdition ? nil : session.document.chapter(at: path).flatMap { session.knownNs($0.start) }
        }
    }
}

// MARK: - What the menu bar can reach

/// Everything the menu bar (the Chapters menu and Undo/Redo) needs to know about the editor in front: which commands
/// are allowed right now (the `can...` flags) and the closures that run them. It is a plain value that the editor
/// window publishes as a SwiftUI "focused value", so the menu always acts on the window that has the keyboard focus.
/// The default values (`false` and empty closures) mean "no editor in front": every menu item is then disabled.
struct ChapterActions {
    // True when the editor is ready for commands that need a loaded file (expand, import, export, revert, playback).
    var canUse = false
    // True when a chapter can be added.
    var canAdd = false
    // True when the start or end of the selected chapter can be set from the player.
    var canSet = false
    // True when "go to chapter start" can work (a chapter is selected).
    var canGo = false
    // True when saving is allowed (an in-place edit, not busy, no errors).
    var canSave = false
    // True when "Generate Edition from Chapter Filter" can be opened (a loaded list that holds a chapter set).
    var canGenerateEdition = false
    // Opens the "Generate Edition from Chapter Filter" sheet (#392).
    var generateEdition: () -> Void = {}
    // True when "Suggest Chapters" can be opened (#294).
    var canSuggest = false
    // Opens the "Suggest Chapters" sheet.
    var suggestChapters: () -> Void = {}
    // True when "Generate Chapter Pictures" can run now, and runs it.
    var canGeneratePictures = false
    var generatePictures: () -> Void = {}
    // Menu command closures: each one does nothing until the window supplies the real action.
    var addAtPlayer: () -> Void = {}
    // Add a chapter at the very start of the file.
    var addAtStart: () -> Void = {}
    // Add a chapter near the end of the file.
    var addAtEnd: () -> Void = {}
    // Set the selected chapter's start from the player.
    var setStart: () -> Void = {}
    // Set the selected chapter's end from the player.
    var setEnd: () -> Void = {}
    // Move the player to the selected chapter's start.
    var goToStart: () -> Void = {}
    // Toggle play and pause in the player.
    var playPause: () -> Void = {}
    // Step the player back one picture.
    var stepBack: () -> Void = {}
    // Step the player forward one picture.
    var stepForward: () -> Void = {}
    // Jump back ten pictures (a "big step") for moving through a long video quickly.
    var bigStepBack: () -> Void = {}
    // Jump forward ten pictures.
    var bigStepForward: () -> Void = {}
    // Unfold every row of the tree.
    var expandAll: () -> Void = {}
    // Fold every row that has children.
    var collapseAll: () -> Void = {}
    // Opens the import flow, which reads chapters from a text, XML or media file.
    var importChapters: () -> Void = {}
    // Opens the export flow, which writes the chapters to a chapter file.
    var exportChapters: () -> Void = {}
    // Throw away edits and show the file's list again.
    var revert: () -> Void = {}
    // Starts a save: checks the list, asks the person to agree, then replaces the file (see `ChapterSession.save`).
    var save: () -> Void = {}
    // True when a chapter picture can be chosen or used.
    var canPicture = false
    // True when the selected chapter has a picture that can be removed.
    var canRemovePicture = false
    // Choose a picture file for the selected chapter.
    var choosePicture: () -> Void = {}
    // Use the picture shown in the player as the chapter's picture.
    var usePicture: () -> Void = {}
    // Removes the picture of the selected chapter.
    var removePicture: () -> Void = {}
    /// Undo and Redo of the file shown now (each tab has its own list).
    // Whether the file in front has an undo step to undo.
    var canUndo = false
    // Whether it has a redo step.
    var canRedo = false
    // Undo the last change to the file in front.
    var undo: () -> Void = {}
    // Redo the change that was undone.
    var redo: () -> Void = {}
    /// The layout of the window (D-139): whether the chapter list is hidden, and the two ways to change the layout.
    // True while the chapter list is hidden to give the player more room.
    var listHidden = false
    // Show or hide the chapter list.
    var toggleList: () -> Void = {}
    // Put all panes back to their default sizes.
    var resetLayout: () -> Void = {}
}

/// The key under which `ChapterActions` is published as a focused value
/// (https://developer.apple.com/documentation/swiftui/view). `FocusedValueKey` is how SwiftUI links a menu command
/// to the window that has focus.
private struct ChapterActionsKey: FocusedValueKey { typealias Value = ChapterActions }

/// Adds the `chapterActions` property to SwiftUI's `FocusedValues` so views can publish it and the menu can read it.
extension FocusedValues {
    // The published actions, or nil when no editor window is in front.
    /// The chapter editor's actions as seen from the menu bar; nil when no editor window has the keyboard.
    var chapterActions: ChapterActions? {
        // Read the value stored under our key.
        get { self[ChapterActionsKey.self] }
        // Store a new value under our key.
        set { self[ChapterActionsKey.self] = newValue }
    }
}

/// What the Undo menu item needs from the window's lists; the app's Workflow provides it, so this file does not need that type (D-534).
protocol ListUndoSource: ObservableObject {
    /// True when a list step (a removal, Clear Input Files) can be brought back.
    var listCanUndo: Bool { get }
    /// The menu text: "Undo" plus the step's name, or plain "Undo".
    var undoMenuTitle: String { get }
    /// Brings the newest list step back.
    func undoList()
}

/// The Chapters menu: every action of the editor, with a shortcut, for people who do not use the mouse. The single
/// letters I, O, N and G work in the player too; these use Option and Command so that they never clash with typing.
// `Commands` adds items to the app's menu bar (https://developer.apple.com/documentation/swiftui/scene).
/// The Chapters menu and its shortcuts.
struct ChapterCommands<Source: ListUndoSource>: Commands {
    // The window's lists, for Undo after Clear Input Files or a removal (D-534); any object that offers list undo, so this file compiles on its own.
    @ObservedObject var workflow: Source
    // The actions of the editor window that has focus; nil when none (`@FocusedValue` fills this in automatically).
    @FocusedValue(\.chapterActions) private var actions
    // The "show chapter pictures" setting, shared with the views through UserDefaults (@AppStorage:
    // https://developer.apple.com/documentation/swiftui/appstorage). Default is on.
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true

    /// Undo and redo through the responder chain, as the system's own items do.
    // `NSApp.sendAction` sends an Objective-C message (such as "undo:") up the responder chain, starting with whatever has focus.
    // Passing nil for `to` means "the first responder that understands it", which is how the system's own Undo item works.
    /// Sends a responder-chain action such as "undo:" to whichever view has the keyboard.
    private func sendToResponders(_ name: String) { NSApp.sendAction(Selector((name)), to: nil, from: nil) }

    /// True when a text field is being typed in and has something of its own to undo.
    /// - Parameter redo: true to ask about Redo, false for Undo.
    private func textFieldCanUndo(redo: Bool) -> Bool {
        // The window's current focused control, if it is a text view that has its own undo manager; otherwise there is no text to undo.
        guard let view = NSApp.keyWindow?.firstResponder as? NSTextView, let manager = view.undoManager else { return false }
        // Ask that text view's own undo manager.
        return redo ? manager.canRedo : manager.canUndo
    }

    // The menu items this scene contributes.
    /// The menu items: undo and redo, then every chapter action.
    var body: some Commands {
        // One undo list per open file: Command-Z undoes the file in front, never one in a hidden tab. Typing in a field still
        // undoes its own text first, and outside the chapter editor this behaves as the system's Undo and Redo do.
        // Replace the system Undo and Redo items so they act on the file in front (each file has its own undo list).
        CommandGroup(replacing: .undoRedo) {
            // The replacement Undo item. The menu text is plain "Undo" like the system's own, or names the step the lists can bring back.
            Button(actions == nil && workflow.listCanUndo ? workflow.undoMenuTitle : "Undo") {
                // The chapter editor in front always goes first; then a text field with typing of its own; only then the lists (D-534).
                if let actions, !textFieldCanUndo(redo: false) { actions.undo() }
                else if actions == nil, !textFieldCanUndo(redo: false), workflow.listCanUndo { workflow.undoList() }
                else { sendToResponders("undo:") }
            }
            // Command-Z, the standard Undo shortcut.
            .keyboardShortcut("z", modifiers: .command)
            // Disabled only when a chapter editor is in front and neither the text field nor the chapter list can undo.
            .disabled(actions != nil && !textFieldCanUndo(redo: false) && !(actions?.canUndo ?? false))
            // The replacement Redo item.
            Button("Redo") {
                // Same rule as Undo, for redo.
                if let actions, !textFieldCanUndo(redo: true) { actions.redo() } else { sendToResponders("redo:") }
            }
            // Shift-Command-Z, the standard Redo shortcut.
            .keyboardShortcut("z", modifiers: [.command, .shift])
            // Same rule as Undo: disabled only when nothing can be redone.
            .disabled(actions != nil && !textFieldCanUndo(redo: true) && !(actions?.canRedo ?? false))
        }
        // The Edit menu entry that builds an ordered set from a filter of the chapters (#392), after Undo and Redo.
        CommandGroup(after: .undoRedo) {
            // Opens the sheet in the editor in front; disabled when no editor is in front or it holds no chapter set.
            Button("Generate Edition from Chapter Filter…") { actions?.generateEdition() }.disabled(actions?.canGenerateEdition != true)
            // Makes the missing chapter pictures of the editor in front (D-370).
            Button("Generate Chapter Pictures") { actions?.generatePictures() }.disabled(actions?.canGeneratePictures != true)
        }
        // A new "Chapters" menu in the menu bar.
        CommandMenu("Chapters") {
            // The Add Chapter at Player Position item runs the action if an editor is in front (`actions?.` does nothing when nil).
            Button("Add Chapter at Player Position") { actions?.addAtPlayer() }
                // Option-Command-N; disabled unless adding is allowed.
                .keyboardShortcut("n", modifiers: [.option, .command]).disabled(actions?.canAdd != true)
            // Add a chapter at the file's start.
            Button("Add Chapter at Start") { actions?.addAtStart() }.disabled(actions?.canAdd != true)
            // Add a chapter at the file's end.
            Button("Add Chapter at End") { actions?.addAtEnd() }.disabled(actions?.canAdd != true)
            // Open the Suggest Chapters sheet in the editor in front (#294).
            Button("Suggest Chapters…") { actions?.suggestChapters() }.disabled(actions?.canSuggest != true)
            // A separator line in the menu.
            Divider()
            // Set the chapter's start from the player.
            Button("Set Start from Player") { actions?.setStart() }
                // Option-Command-I (the same letter as the player's own "in" key).
                .keyboardShortcut("i", modifiers: [.option, .command]).disabled(actions?.canSet != true)
            // Set the chapter's end from the player.
            Button("Set End from Player") { actions?.setEnd() }
                // Option-Command-O: "out" point, matching the player's own O key.
                .keyboardShortcut("o", modifiers: [.option, .command]).disabled(actions?.canSet != true)
            // Move the player to the chapter's start.
            Button("Go to Chapter Start") { actions?.goToStart() }
                // Option-Command-G: "go to", matching the player's own G key.
                .keyboardShortcut("g", modifiers: [.option, .command]).disabled(actions?.canGo != true)
            // A separator line in the menu between groups of items.
            Divider()
            // Choose a picture file for the chapter.
            Button("Choose Chapter Picture…") { actions?.choosePicture() }.disabled(actions?.canPicture != true)
            // Use the picture the player is showing; needs both a picture-capable chapter and a ready player.
            Button("Use Shown Frame as Chapter Picture") { actions?.usePicture() }
                // Needs both a chapter that can take a picture and a ready player showing that file.
                .disabled(actions?.canPicture != true || !(actions?.canUse ?? false))
            // Remove the chapter's picture; enabled only when the selected chapter has one.
            Button("Remove Chapter Picture") { actions?.removePicture() }.disabled(actions?.canRemovePicture != true)
            // A checkbox bound to the picture setting.
            Toggle("Show Chapter Pictures", isOn: $showPictures)
            // A separator line in the menu between groups of items.
            Divider()
            // Play or pause the player's video.
            Button("Play or Pause") { actions?.playPause() }
                // Option-Command-P; Option is added so the key never clashes with typing in a text field.
                .keyboardShortcut("p", modifiers: [.option, .command]).disabled(actions?.canUse != true)
            // Step the player back one picture.
            Button("Step Back") { actions?.stepBack() }
                // Option-Command-Left arrow.
                .keyboardShortcut(.leftArrow, modifiers: [.option, .command]).disabled(actions?.canUse != true)
            // Step the player forward one picture.
            Button("Step Forward") { actions?.stepForward() }
                // Option-Command-Right arrow.
                .keyboardShortcut(.rightArrow, modifiers: [.option, .command]).disabled(actions?.canUse != true)
            // Step the player back ten pictures.
            Button("Step Back by Ten") { actions?.bigStepBack() }
                // Adding Shift to the arrow gives the bigger step.
                .keyboardShortcut(.leftArrow, modifiers: [.option, .command, .shift]).disabled(actions?.canUse != true)
            // Step the player forward ten pictures.
            Button("Step Forward by Ten") { actions?.bigStepForward() }
                // Adding Shift to the arrow gives the bigger step.
                .keyboardShortcut(.rightArrow, modifiers: [.option, .command, .shift]).disabled(actions?.canUse != true)
            // A separator line in the menu between groups of items.
            Divider()
            // Unfold every row of the chapter tree.
            Button("Expand All") { actions?.expandAll() }.disabled(actions?.canUse != true)
            // Fold every row that has children.
            Button("Collapse All") { actions?.collapseAll() }.disabled(actions?.canUse != true)
            // A separator line in the menu between groups of items.
            Divider()
            // The label changes with the state: show or hide the chapter list.
            Button(actions?.listHidden == true ? "Show Chapter List" : "Hide Chapter List") { actions?.toggleList() }
                // Control-Command-S shows or hides the chapter list; Option-Command-S (below) saves.
                .keyboardShortcut("s", modifiers: [.control, .command]).disabled(actions == nil)
            // Put the panes back to default sizes.
            Button("Reset Layout") { actions?.resetLayout() }.disabled(actions == nil)
            // A separator line in the menu between groups of items.
            Divider()
            // Read chapters from a file into the list (the list is then checked as for any change).
            Button("Import Chapters…") { actions?.importChapters() }.disabled(actions?.canUse != true)
            // Export the chapters to a file.
            Button("Export Chapters…") { actions?.exportChapters() }.disabled(actions?.canUse != true)
            // Revert to the file's own list.
            Button("Revert to File") { actions?.revert() }.disabled(actions?.canUse != true)
            // Save the chapters into the file.
            Button("Save Chapters…") { actions?.save() }
                // Option-Command-S saves; disabled until a save is allowed.
                .keyboardShortcut("s", modifiers: [.option, .command]).disabled(actions?.canSave != true)
        }
    }
}

// MARK: - The tree

/// The right-click menu on the tree, and the same actions under the Edit button, so that they can be reached without a
/// mouse. `path` is the row it was opened on (nil for the empty part of the tree).
// A `View` is SwiftUI's building block: a value describing part of the screen (https://developer.apple.com/documentation/swiftui/view).
/// The menu of tree actions (add, move, duplicate, remove, bars, bulk changes), shared by the right-click menu and the Edit button.
private struct ChapterMenuContent: View {
    // Observed so the menu items refresh when the session changes.
    @ObservedObject var session: ChapterSession
    // The window's model, used for copying between files and the player position.
    let model: ChapterEditorModel
    // The row the menu was opened on, or nil.
    let path: ChapterPath?

    // True when the row is a chapter, false for a set or for the empty part.
    private var isChapter: Bool { path.map { !$0.isEdition } ?? false }
    // True when the row can be edited; the empty part counts as editable (adding a set is allowed there).
    private var editable: Bool { path.map { session.document.isEditable($0) } ?? true }
    // True when the row is a chapter that has sub-chapters.
    private var hasChildren: Bool { path.flatMap { session.document.chapter(at: $0) }.map { !$0.children.isEmpty } ?? false }
    // The player's position when it shows this file, for adding a chapter at that time.
    private var player: Int64? { model.playerPosition(for: session) }

    // SwiftUI calls `body` to get the menu's content whenever the session changes.
    /// The menu's content: a stack of the items below.
    var body: some View {
        // All items are disabled while a save or check is running.
        Group { items }.disabled(session.locked || session.busy)
    }

    // `@ViewBuilder` lets the property list several views without wrapping them in a container.
    /// All the menu items; each is disabled when the row, the lock or the edition does not allow it.
    @ViewBuilder private var items: some View {
        // Add a set before the row; not offered on the empty part.
        Button("Add New Edition Before") { session.addEdition(before: true, relativeTo: path) }.disabled(path == nil)
        // Add a set after the row (or at the end for the empty part).
        Button("Add New Edition After") { session.addEdition(before: false, relativeTo: path) }
        // A separator line in the menu between groups of items.
        Divider()
        // Add a chapter before the row.
        Button("Add New Chapter Before") { session.addChapter(before: true, relativeTo: path, player: player) }
            // Read-only rows cannot take a new chapter.
            .disabled(path != nil && !editable)
        // Add a chapter after the row.
        Button("Add New Chapter After") { session.addChapter(before: false, relativeTo: path, player: player) }
            // Read-only rows cannot take a new chapter.
            .disabled(path != nil && !editable)
        // Add a sub-chapter inside the chapter.
        Button("Add New Sub-chapter Inside") { if let path { session.addSubChapter(into: path, player: player) } }
            // Only an editable chapter (not a set) can hold sub-chapters.
            .disabled(!isChapter || !editable)
        // Open the bulk sheet to generate sub-chapters.
        Button("Generate Sub-chapters…") { session.bulk = ChapterBulkRequest(kind: .generate, selection: path) }
            // Only an editable chapter (not a set) can be given generated sub-chapters.
            .disabled(!isChapter || !editable)
        // Open the sheet that builds an ordered set from a filter of the chapters (#392).
        Button("Generate Edition from Chapter Filter…") { session.editionFilter = EditionFilterOpening(selection: path) }
            // Needs a loaded list with at least one chapter set.
            .disabled(session.document.editions.isEmpty)
        // Open the sheet that suggests chapters from scene changes, black pictures and silences (#294).
        Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: path) }
            // Needs a loaded file that is not busy.
            .disabled(!session.canSuggest)
        // Make the missing chapter pictures (D-370).
        Button("Generate Chapter Pictures") { Task { await session.generateChapterPictures() } }
            .disabled(!session.generatePictures.enabled)
            .help(session.generatePictures.reason ?? "Make a picture for each chapter that has none, from the first clear picture without text near its start")
        // Move the chapter up or down: only in an ordered set, where the order is the play order.
        Button("Move Chapter Up") { if let path { session.moveChapter(path, by: -1) } }
            .disabled(path.map { !session.canMoveChapter($0, by: -1) } ?? true) // greyed with no row, or when the chapter cannot move that way (first or last, or not in an ordered set)
        // Move the chapter one place later in the play order.
        Button("Move Chapter Down") { if let path { session.moveChapter(path, by: 1) } }
            .disabled(path.map { !session.canMoveChapter($0, by: 1) } ?? true) // same rule as Move Up
        Divider() // a thin separator line in the menu
        // Rename: edits the row's main name in place in the list.
        Button("Rename") { if let path { session.beginRename(path) } }
            // Needs a row that can be edited.
            .disabled(path == nil || !editable)
        // Duplicate the selected set or chapter just after itself.
        Button("Duplicate Selected Edition or Chapter") { if let path { session.duplicate(path) } }
            // Needs a row that can be edited.
            .disabled(path == nil || !editable)
        // Choose a picture file for the chapter.
        Button("Choose Chapter Picture…") { if let path { session.chooseImage(for: path) } }
            // Only an editable chapter can have a picture.
            .disabled(!isChapter || !editable)
        // The black-bar tool is a setting the person turns on in Settings. Choosing the item finds black bars in the
        // chapter's picture in a background task; the conditions for enabling it follow the button.
        // The "..." in the title below (a single ellipsis character) follows the macOS convention for an item that opens a sheet or asks for more input.
        if PictureSettings.offerBars {
            Button("Remove Black Bars…") { if let path { Task { await session.findBlackBars(at: path) } } }
                // Needs a chapter with a picture, no picture work running, and an editable row.
                .disabled(!isChapter || !editable || session.picturesWorking
                          || path.flatMap { session.document.chapter(at: $0)?.picture } == nil)
        }
        // Remove the selected chapter's picture.
        Button("Remove Chapter Picture") { if let path { session.removePicture(at: path) } }
            // Needs a chapter with a picture.
            .disabled(!isChapter || !editable || path.flatMap { session.document.chapter(at: $0)?.picture } == nil)
        // A submenu to copy the row to another open file.
        Menu("Copy to Another File") {
            // One item for each other open tab.
            ForEach(model.sessions.filter { $0.id != session.id }) { other in
                // Copy the selected row into the other open file (the copy is one undo step there).
                Button(other.name) { if let path { model.copy(path, from: session, to: other) } }
            }
            // Choose another file to copy into; it opens in a new tab.
            Button("Open Another File…") { model.openAnother() }
        }
        // The submenu needs a selected row to copy.
        .disabled(path == nil)
        // Remove the selected set or chapter.
        Button("Remove Selected Edition or Chapter") { if let path { session.remove(path) } }
            // Only an editable row can be removed.
            .disabled(path == nil || !editable)
        // Open the bulk sheet to renumber sub-chapters.
        Button("Renumber Sub-chapters…") { session.bulk = ChapterBulkRequest(kind: .renumber, selection: path) }
            // Needs a chapter that has sub-chapters.
            .disabled(!isChapter || !hasChildren || !editable)
        // Open the bulk sheet with the "shift" tab.
        Button("Additional Modifications…") { session.bulk = ChapterBulkRequest(kind: .shift, selection: path) }
        Divider() // separator between the bulk item and the fold items
        // Unfold every row of the chapter tree.
        Button("Expand All") { session.expandAll() }
        // Fold every row that has children.
        Button("Collapse All") { session.collapseAll() }
    }
}

/// The in-place name box of a row being renamed (build 84, P16). Return or clicking away keeps the new name as one Undo
/// step; Escape puts the old name back.
private struct ChapterRenameField: View {
    // The session that holds the chapters.
    @ObservedObject var session: ChapterSession
    // The row being renamed.
    let path: ChapterPath
    // The text in the box; starts as the name the row shows.
    @State private var text = ""
    // True while the box has the keyboard.
    @FocusState private var focused: Bool

    // Keeps the typed name, once, and closes the box.
    private func commit() {
        // Already closed (Escape, or Return before the focus change): nothing more to do.
        guard session.renaming == path else { return }
        session.renaming = nil
        // Only a real change makes an Undo step; the session ignores an unchanged name.
        session.rename(path, to: text)
    }

    // The box.
    var body: some View {
        TextField("Name", text: $text)
            .textFieldStyle(.roundedBorder).focused($focused)
            // Show the current main name (empty when it has none) and take the keyboard.
            .onAppear {
                let current = path.isEdition ? (session.document.edition(path)?.firstName ?? "") : (session.document.chapter(at: path)?.firstName ?? "")
                text = current
                focused = true
            }
            // Return keeps the name.
            .onSubmit { commit() }
            // Clicking elsewhere keeps the name too.
            .onChange(of: focused) { now in if !now { commit() } }
            // Escape cancels.
            .onExitCommand { session.renaming = nil }
            .accessibilityLabel("Chapter name")
    }
}

/// One row of the tree: indent, fold arrow, icon, name, optional picture, start, end, flags and a warning mark.
/// The columns have fixed widths that match the header in `ChapterTreeView`.
private struct ChapterRowView: View {
    // The session that holds the chapters.
    @ObservedObject var session: ChapterSession
    // The row to draw: path, whether it has children and whether it is folded.
    let row: ChapterSession.Row
    // The shared "show chapter pictures" setting (stored in UserDefaults), on by default.
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true
    // The "Plays at" column (#392): where the row plays on an ordered set's own clock, or the set's total length on its
    // own row. Nil in a set that is not ordered; `showPlays` says whether any set needs the column at all.
    var playsAt: String?
    // True when the column is drawn, so that every row and the header keep the same widths.
    var showPlays = false

    // SwiftUI calls `body` to get the row's content whenever the session changes.
    /// One row of the tree: a chapter set or a chapter, with its times, name and flags.
    var body: some View {
        // The row's path, used for every lookup below.
        let path = row.path
        // A warning text when the output format would leave something out of this row, or nil.
        let mark = ChapterOutput.leftOut(session.document, path, output: session.output)
        // The chapter (nil for a set).
        let chapter = session.document.chapter(at: path)
        // One horizontal line holding all columns.
        HStack(spacing: 0) {
            // The name column: indent, fold arrow, icon and name, which takes all the spare width.
            HStack(spacing: 4) {
                // An invisible spacer 14 points wide for each level of nesting.
                Color.clear.frame(width: CGFloat(path.depth) * 14, height: 1)
                // Rows with children get a fold arrow.
                if row.hasChildren {
                    // The fold arrow is a button that toggles folding of this row.
                    Button { session.toggle(path) } label: {
                        // Right when folded, down when open.
                        Image(systemName: row.collapsed ? "chevron.right" : "chevron.down").frame(width: 12)
                    }
                    // A plain style, not a bordered button.
                    .buttonStyle(.plain)
                    // Hidden from VoiceOver because the row has its own "Expand" action below.
                    .accessibilityHidden(true)
                // No children: keep the space so names line up.
                } else {
                    // An invisible placeholder of the same width.
                    Color.clear.frame(width: 12, height: 1)
                }
                // An icon: a stack for a set, a bookmark for a chapter, a different one for sub-chapters.
                Image(systemName: path.isEdition ? "rectangle.stack" : (path.depth > 1 ? "bookmark.circle" : "bookmark"))
                    // Dimmed, and hidden from VoiceOver because the row has its own spoken label.
                    .foregroundStyle(.secondary).accessibilityHidden(true)
                // While this row is being renamed, a text box replaces the name.
                if session.renaming == path {
                    ChapterRenameField(session: session, path: path)
                } else {
                // The display name, or "(no name)" when the row has none.
                Text(session.displayName(path))
                    // Chapter sets are drawn semibold so they stand out from their chapters.
                    .fontWeight(path.isEdition ? .semibold : .regular)
                    // Dim a name that is only the placeholder.
                    .foregroundStyle(session.displayName(path) == "(no name)" ? .secondary : .primary)
                    // A long name is cut to one line so every row has the same height.
                    .lineLimit(1)
                    // Double-click the name to rename it in place. It runs beside the list's own click, so a single click selects at once
                    // and is not held back while the list waits to see whether a second click follows (#542 item 6).
                    .simultaneousGesture(TapGesture(count: 2).onEnded { session.beginRename(path) })
                }
            }
            // The name column takes all the spare width.
            .frame(maxWidth: .infinity, alignment: .leading)
            // A thumbnail when pictures are shown.
            if showPictures { ChapterThumbnail(session: session, chapter: path.isEdition ? nil : chapter) }
            // The start time, in a fixed-width digit font so times line up.
            Text(chapter.map { session.timeText($0.start) } ?? "").monospacedDigit().frame(width: session.timeColumnWidth, alignment: .leading)
            // The end time, empty when the chapter has no end.
            Text(chapter?.end.map { session.timeText($0) } ?? "").monospacedDigit().frame(width: session.timeColumnWidth, alignment: .leading)
            // The virtual time of an ordered set (#392): the chapter's place on the set's own clock, and the set's total.
            if showPlays { Text(playsAt ?? "").monospacedDigit().frame(width: session.timeColumnWidth, alignment: .leading) }
            // The flags, such as Default or Hidden.
            Text(session.flags(path)).foregroundStyle(.secondary).lineLimit(1).frame(width: 130, alignment: .leading)
            // The warning column, a fixed 22 points wide.
            Group {
                // A warning mark if something would be left out.
                if let mark {
                    // An orange triangle with the explanation as its tooltip.
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange).help(mark)
                } else {
                    // No warning: an empty cell keeps the columns lined up.
                    Color.clear
                }
            }
            // Give the warning column its fixed width.
            .frame(width: 22)
        }
        // Smaller text for the whole row.
        .font(.callout)
        // One accessibility element for the whole row (children are ignored) so VoiceOver reads a single sentence.
        .accessibilityElement(children: .ignore)
        // The one sentence VoiceOver reads for the whole row.
        .accessibilityLabel(session.spoken(path) + (playsAt.map { path.isEdition ? ", plays \($0) in all" : ", plays at \($0)" } ?? ""))
        // A VoiceOver action to fold or unfold.
        .accessibilityAction(named: row.collapsed ? "Expand" : "Collapse") { if row.hasChildren { session.toggle(path) } }
        // A VoiceOver action to rename, because the double-click is not reachable from VoiceOver.
        .accessibilityAction(named: "Rename") { session.beginRename(path) }
        // Dropping a picture file on the row sets the chapter's picture.
        .onDrop(of: [.fileURL], isTargeted: nil) { providers in session.dropPicture(providers, on: path) }
    }
}

/// The tree: a column header, the list of rows with a context menu, and a hint when there are no chapters.
private struct ChapterTreeView: View {
    // The model whose list is shown; observed so the rows refresh when it changes.
    @ObservedObject var session: ChapterSession
    // The window's model, passed on to the context menu.
    let model: ChapterEditorModel
    // The shared "show chapter pictures" setting (stored in UserDefaults), on by default.
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true

    // SwiftUI's List selects a set of paths; this adapter turns the session's single selection into a set and back.
    /// Adapts the session's single selected path to the Set SwiftUI's List wants, and back.
    private var selection: Binding<Set<ChapterPath>> {
        // Reading: the one selected path as a set, or an empty set.
        Binding(get: { session.selection.map { [$0] } ?? [] },
                // Writing: take the newly added path, or the first, so the selection stays single.
                set: { new in session.selection = new.first { $0 != session.selection } ?? new.first })
    }

    // For each chapter set, its clock when it is an ordered set (nil otherwise), worked out once for the whole tree.
    /// One clock per chapter set (nil for sets that are not ordered), worked out once per redraw rather than once per row.
    private var timelines: [OrderedTimeline?] {
        // map over the set numbers: orderedTimeline(of:) builds the set's clock; the closure resolves each chapter time to nanoseconds.
        session.document.editions.indices.map { number in session.document.orderedTimeline(of: number) { session.knownNs($0) } }
    }

    /// The text of the "Plays at" cell of a row (#392): a chapter's place on its ordered set's clock, or the set's total.
    /// - Parameters:
    ///   - row: the row.
    ///   - clocks: the sets' clocks from `timelines`.
    private func playsAt(_ row: ChapterSession.Row, _ clocks: [OrderedTimeline?]) -> String? {
        // Same places as the chapter times, so the columns read alike (D-235).
        // Only rows of an ordered set have a clock.
        guard clocks.indices.contains(row.path.edition), let clock = clocks[row.path.edition] else { return nil }
        // The set's own row shows its total length, marked when a chapter that plays has no usable end.
        if row.path.isEdition { return session.lengthText(clock.total) + (clock.complete ? "" : " or more") }
        // A chapter shows where it starts on the clock.
        return clock.starts[row.path.chapter].map { session.lengthText($0) }
    }

    // SwiftUI calls `body` to get the tree's content whenever the session changes.
    /// The chapter tree: a header row, the list of rows and an optional hint.
    var body: some View {
        // The sets' clocks, once for the whole tree, and whether any set needs the extra column.
        let clocks = timelines
        let showPlays = clocks.contains { $0 != nil } // true when any set is ordered, so the "Plays at" column is drawn
        // The header row, the list and the optional hint, stacked with no gap.
        VStack(spacing: 0) {
            // The column titles, matching the widths in the row view.
            HStack(spacing: 0) {
                // The name column takes all the spare width, as in the rows.
                Text("Name").frame(maxWidth: .infinity, alignment: .leading)
                // The picture column is drawn only while pictures are shown, 44 points wide as in the rows.
                if showPictures { Text("Picture").frame(width: 44, alignment: .leading) }
                // Start column: the same width as the row's start text (104 points, or 148 for nine decimal places).
                Text("Start").frame(width: session.timeColumnWidth, alignment: .leading)
                // End column: the same width as the row's end text.
                Text("End").frame(width: session.timeColumnWidth, alignment: .leading)
                // The "Plays at" column of an ordered set, drawn only when some set is ordered (#392).
                if showPlays {
                    Text("Plays at").frame(width: session.timeColumnWidth, alignment: .leading) // column heading; the width matches the time columns
                        .help("Where the chapter starts on an ordered set's own clock, which counts only the parts that play. The set's own row shows its total length.") // tooltip: explains the ordered set's own clock
                }
                // Flags column: 130 points, the same width as the row's flags text.
                Text("Flags").frame(width: 130, alignment: .leading)
                // The warning column has no title.
                Color.clear.frame(width: 22)
            }
            // Small bold grey text so the header reads as a heading, not as data.
            .font(.caption.bold()).foregroundStyle(.secondary)
            // The empty cell above the warning marks would otherwise take half the height from the list.
            // Do not let the header grow vertically.
            .fixedSize(horizontal: false, vertical: true)
            // Space around the header text.
            .padding(.horizontal, 10).padding(.vertical, 4)
            // Skip the header for VoiceOver (the rows speak for themselves).
            .accessibilityHidden(true)
            // A thin line separating the header from the rows.
            Divider()
            // A list whose selection is the session's selected path (through the adapter above).
            List(selection: selection) {
                // One row view for each visible row; folded rows' children are not included.
                ForEach(session.visibleRows) { row in
                    // The tag links the row to its path for selection.
                    ChapterRowView(session: session, row: row, playsAt: playsAt(row, clocks), showPlays: showPlays).tag(row.path)
                }
            }
            // The right-click menu; `items` holds the row that was clicked (empty for the blank part).
            .contextMenu(forSelectionType: ChapterPath.self) { items in
                // The same content as the Edit menu.
                ChapterMenuContent(session: session, model: model, path: items.first)
            }
            // A spoken name for the whole list.
            .accessibilityLabel("Chapters")
            // Show a hint when there are no sets.
            if session.document.editions.isEmpty {
                // The hint says how to make the first chapter.
                Text("This file has no chapters. Use Add Chapter at Player Position, the Edit menu, or Suggest Chapters to make some.")
                    // Styled as a quiet note.
                    .font(.callout).foregroundStyle(.secondary).padding(8)
                // The fourth way into the sheet.
                Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: nil) }.disabled(!session.canSuggest)
            }
        }
        // A plain window-coloured background.
        .background(.background)
        // A thin, light outline around the whole tree.
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.secondary.opacity(0.3)))
    }
}

// MARK: - The details pane

/// The setting for typed values (D-237, #393): whether a value the person typed is applied when the box loses the keyboard
/// (they click or tab elsewhere), as well as on Return. On by default; Escape always cancels the edit.
enum TypedValueSetting {
    // The name the setting is stored under in the app's preferences.
    static let applyOnFocusLossKey = "ApplyTypedValueOnFocusLoss"
    // The value used until the person changes it: apply on losing the keyboard.
    static let applyOnFocusLossDefault = true

    /// What a box does when it loses the keyboard. Pure, so a test can check it without a window.
    enum OnFocusLoss: Equatable {
        // Nothing was typed that differs from the stored value.
        case nothing
        // Apply the typed text exactly as Return would.
        case apply
        // The setting is off: put the stored value back so the box never shows a value that was not applied.
        case revert
    }

    /// Decides what losing the keyboard does.
    /// - Parameters:
    ///   - typed: the text in the box.
    ///   - stored: the text the model shows for the value.
    ///   - setting: true when the setting says to apply on losing the keyboard.
    /// - Returns: `.nothing` when the text equals the stored value, otherwise `.apply` (setting on) or `.revert` (setting off).
    static func onFocusLoss(typed: String, stored: String, setting: Bool) -> OnFocusLoss {
        // Same text: nothing to apply and nothing to put back.
        if typed == stored { return .nothing }
        // Different text: apply it, or drop it, according to the setting.
        return setting ? .apply : .revert
    }
}

/// A time typed as text, with Set from Player. Committed on Return, or (setting, on by default, D-237) when the field loses
/// the keyboard. Escape cancels and puts the old value back. A bad value gets the same message either way.
// A text box for a time with an optional "Set from Player" button.
/// A text box for a time with a "Set from Player" button; it applies on Return or when the box loses the keyboard.
private struct ChapterTimeField: View {
    // The field's label, also used for VoiceOver.
    let title: String
    // The time as text, from the model.
    let text: String
    // An optional note under the field.
    var hint: String?
    // True when the time cannot be changed.
    var readOnly = false
    // True when an empty value is allowed (for the end time).
    var allowsNone = false
    // The grey example shown in an empty box; it has as many decimal places as the times in the list (D-235).
    var example = "0:00:00.000"
    // Called with the typed text; returns false when it is not a valid time.
    let commit: (String) -> Bool
    // An optional "Set from Player" action.
    var setFromPlayer: (() -> Void)?

    // What the person is typing; it is separate from `text` so half-typed values are never stored.
    @State private var draft = ""
    // True after a bad entry, to show a message.
    @State private var bad = false
    // Whether the field has the keyboard.
    @FocusState private var focused: Bool
    // The setting: apply a typed value when the field loses the keyboard (D-237). On unless the person turned it off.
    @AppStorage(TypedValueSetting.applyOnFocusLossKey) private var applyOnFocusLoss = TypedValueSetting.applyOnFocusLossDefault

    // The one way a typed value is applied, for Return and for losing the keyboard alike, so the two never differ:
    // commit the text; a refused value shows the message and keeps what was typed.
    // Text identical to the shown value is not a change. This matters since the shown value of a time can be rounded for
    // the output (D-235): pressing Return on an untouched box must not turn the exact stored time into the rounded one.
    /// Applies the typed text unless it equals the shown text, so a rounded display never overwrites an exact stored time.
    private func submit() {
        // Nothing was changed, so nothing is applied and any old error goes.
        if draft == text { bad = false; return }
        // Ask the owner's closure to store the value; false means refused, which shows the message.
        bad = !commit(draft)
    }

    // SwiftUI calls `body` to get the field's content.
    /// The field's content: the box, the Set from Player button and the messages.
    var body: some View {
        // A stack with the field and its messages.
        VStack(alignment: .leading, spacing: 2) {
            // Field and button side by side.
            HStack {
                // The field; the grey hint text shows the expected format.
                TextField(title, text: $draft, prompt: Text(allowsNone ? "None" : example))
                    // A bordered box so it looks like an editable field.
                    .textFieldStyle(.roundedBorder)
                    // Digits of equal width so times line up.
                    .monospacedDigit()
                    // Links `focused` to the keyboard focus of this field.
                    .focused($focused)
                    // A read-only chapter cannot be edited.
                    .disabled(readOnly)
                    // On Return: try to commit; `bad` is true when it failed.
                    .onSubmit { submit() }
                    // On Escape: drop the edit and show the stored value again (nothing is applied).
                    .onExitCommand { draft = text; bad = false }
                    // The label VoiceOver reads for the field.
                    .accessibilityLabel(title)
                // Only show the button when an action was supplied.
                if let setFromPlayer {
                    // A button that sets the time from the player.
                    Button("Set from Player", action: setFromPlayer).disabled(readOnly)
                        // The label VoiceOver reads for the button.
                        .accessibilityLabel("Set \(title.lowercased()) from the player")
                }
            }
            // A bad entry: say how to type a time.
            if bad {
                // Explain the expected form of a time: hours, minutes, seconds and up to nine decimal places (D-235).
                Label("That is not a time. Use hours:minutes:seconds, with up to nine decimal places, such as 0:41.174 or 0:00:41.174000000.", systemImage: "exclamationmark.triangle.fill")
                    // Small red text, with a warning icon, so the error is not missed.
                    .font(.caption).foregroundStyle(.red)
            // Without an error, show the optional hint instead (for example that a time is not on a picture).
            } else if let hint {
                // A small information note.
                Label(hint, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
            }
        }
        // Show the current value when the view appears.
        .onAppear { draft = text }
        // When the model's value changes, show it unless the person is typing; clear any error.
        .onChange(of: text) { new in if !focused { draft = new }; bad = false }
        // When the field loses the keyboard, apply or drop what was typed, as the setting says.
        .onChange(of: focused) { now in
            // Only when it has just lost the keyboard.
            guard !now else { return }
            // Apply (same path as Return, so a bad value shows the same message), drop it, or do nothing.
            switch TypedValueSetting.onFocusLoss(typed: draft, stored: text, setting: applyOnFocusLoss) {
            case .apply: submit() // apply the typed text, as Return does
            case .revert: draft = text; bad = false // put the shown text back and clear the refusal
            case .nothing: break // nothing differs, so nothing to do
            }
        }
        // If the view goes away while still holding the keyboard (another chapter chosen, the window closed), apply the
        // edit now, from this view's own chapter, so it is not lost; the closure still holds the chapter it was made for.
        .onDisappear {
            // Apply the half-typed edit now, so it is not lost when the view goes away with the keyboard still in the box.
            if focused, applyOnFocusLoss, draft != text { submit() }
        }
    }
}

/// A language tag: typed (with suggestions under the box as you type, #367), or chosen with the labelled "Choose…"
/// button (language, then script and region). The worker checks it against the IANA registry; a tag that is not valid
/// shows why.
struct LanguageTagField: View {
    // The tag text, shared with the caller.
    @Binding var language: String
    // True when the field cannot be changed.
    var disabled = false
    // The shared service that checks tags and holds the lists; `@ObservedObject` redraws this view when it changes.
    @ObservedObject private var service = LanguageTagService.shared
    // Whether the picker popover is open.
    @State private var showing = false

    // SwiftUI calls `body` to get the field's content.
    /// The language field's content: the text box, a validity mark and a button that opens the tag builder.
    var body: some View {
        // Text field, check mark and button in a row.
        HStack(spacing: 4) {
            // The text field with suggestions (another view, defined in another file).
            LanguageSuggestionField(
                // The bound tag text and whether the field is locked.
                text: $language, disabled: disabled,
                // Tooltip: the name of the language, or an example.
                help: service.cached(language)?.name ?? "A language tag such as en, en-ZA or zh-Hant-TW. Suggestions appear as you type.",
                // The suggestions as the person types.
                suggest: { typed in
                    // Nothing to suggest before the lists have been read.
                    guard let lists = service.lists else { return [] }
                    // Ask the composer for matches, putting recently used tags first.
                    return LanguageTagComposer.suggestions(lists, typed, recent: service.recent)
                },
                // When a suggestion is chosen, remember it as recent.
                picked: { service.remember($0) })
                // A fixed size so the row layout does not change while typing.
                .frame(width: 110, height: 22)
                // Ask the helper to check the tag each time it changes.
                .onChange(of: language) { service.ask($0) }
            // When the helper has said the tag is not valid, show a red cross.
            if let check = service.cached(language), !check.valid {
                // The tooltip gives the helper's reason.
                Image(systemName: "xmark.circle.fill").foregroundStyle(.red).help(check.reason ?? "This is not a valid language tag.")
                    // The same reason is spoken by VoiceOver.
                    .accessibilityLabel("Not a valid language tag. \(check.reason ?? "")")
            }
            // The "Choose…" button opens the popover.
            Button("Choose…") { showing = true }
                // A small bordered button, locked when the field is.
                .buttonStyle(.bordered).controlSize(.small).disabled(disabled)
                // The tooltip.
                .help("Choose a language, script and region")
                // The label VoiceOver reads.
                .accessibilityLabel("Choose a language, script and region")
                // The popover that lets the person build a tag from a language, script and region.
                .popover(isPresented: $showing, arrowEdge: .bottom) { LanguageTagPopover(tag: $language, showing: $showing) }
        }
        // On appearing, check the current tag and read the lists.
        .onAppear { service.ask(language); service.loadLists() }
    }
}

/// The picker: one search for the language, then optional script, region and variant, and the tag it makes in words.
struct LanguageTagPopover: View {
    // The tag, two-way bound to the caller.
    @Binding var tag: String
    // True while the popover is shown; set to false to close it.
    @Binding var showing: Bool
    // The shared service that checks tags and holds the lists.
    @ObservedObject private var service = LanguageTagService.shared
    // What was typed in the search box.
    @State private var query = ""
    // The language subtag chosen in the list, such as "en" or "zh".
    @State private var language = ""
    // The script subtag, such as "Hant" (the writing system), or empty.
    @State private var script = ""
    // The region subtag, such as "GB" or "BR", or empty.
    @State private var region = ""
    // The variant subtag (a rarer dialect or spelling marker), or empty.
    @State private var variant = ""
    // True when the custom text box is shown.
    @State private var custom = false
    // What was typed in the custom box.
    @State private var typed = ""

    // The tag made by the choices, or the typed text in custom mode.
    /// The tag made by the menu choices, or the typed text (trimmed) in custom mode.
    private var composed: String {
        // In custom mode use the typed text, with spaces removed from both ends.
        custom ? typed.trimmingCharacters(in: .whitespaces)
               // Otherwise build the tag from the chosen parts, for example "zh" + "Hant" + "TW" gives "zh-Hant-TW".
               : LanguageTagComposer.compose(language: language, script: script, region: region, variant: variant)
    }

    // Use a tag: store it, remember it and close the popover.
    /// Uses a tag: hands it back, remembers it as recent and closes the popover.
    private func choose(_ chosen: String) {
        // Hand the tag back to the caller.
        tag = chosen
        // Remember it so it appears in the recent list next time.
        service.remember(chosen)
        // Close the popover.
        showing = false
    }

    /// Fill the menus from a tag; a tag the menus cannot show exactly goes to the custom box.
    /// - Parameter current: the tag to show.
    private func apply(_ current: String) {
        // A tag the menus can show exactly.
        if LanguageTagComposer.fitsTheMenus(current) {
            // Split into language, script, region and variant.
            let parts = LanguageTagComposer.split(current)
            // Use the canonical language form when the lists are loaded.
            language = service.lists.map { LanguageTagComposer.canonicalLanguage($0, parts.language) } ?? parts.language
            // Fill in the other parts from the split tag.
            script = parts.script; region = parts.region; variant = parts.variant
        // Otherwise show the tag as typed in custom mode.
        } else {
            // The tag has parts the menus cannot show, so edit it as plain text.
            custom = true; typed = current
        }
    }

    // Fill the menus from the current tag when the popover opens.
    /// Fills the menus from the current tag when the popover opens.
    private func start() {
        // The tag as it stands, without surrounding spaces.
        let current = tag.trimmingCharacters(in: .whitespaces)
        // Nothing to show for an empty or undetermined tag.
        if current.isEmpty || current.lowercased() == "und" { return }
        // Fill the menus from the current tag.
        apply(current)
    }

    // SwiftUI calls `body` to get the popover's content.
    /// The popover's content: menus for language, script and region, or a custom box.
    var body: some View {
        // A column; the content depends on custom mode.
        VStack(alignment: .leading, spacing: 8) {
            // Custom mode: a plain text box for any tag.
            if custom {
                // The custom box; the grey prompt shows two example tags.
                TextField("Language tag", text: $typed, prompt: Text("e.g. de-CH-1996 or x-private"))
                    // A bordered style and a VoiceOver label.
                    .textFieldStyle(.roundedBorder).accessibilityLabel("Custom language tag")
                    // Ask the helper to check the tag as it is typed.
                    .onChange(of: typed) { service.ask($0) }
                // Return to the language list and menus.
                Button("Back to the Pickers") { custom = false }.buttonStyle(.link)
            // Picker mode: a search box, the language list and the part menus.
            } else {
                // The search box for the language's name or code.
                TextField("Search languages", text: $query, prompt: Text("Name or code"))
                    // A bordered box with a VoiceOver label.
                    .textFieldStyle(.roundedBorder).accessibilityLabel("Search languages")
                // The scrolling list of matching languages.
                languageList
                // Script, region and variant menus once a language is chosen.
                if !language.isEmpty { partMenus }
            }
            // A line saying what the tag is.
            readout
            // The bottom row of buttons.
            HStack {
                // Switch to the custom box, starting from the current tag.
                Button("Custom Tag…") { typed = composed; custom = true; service.ask(typed) }.disabled(custom)
                // An elastic gap that pushes the buttons to the right.
                Spacer()
                // Cancel closes the popover; the Escape key triggers it.
                Button("Cancel") { showing = false }.keyboardShortcut(.cancelAction)
                // Use the helper's canonical form of the tag if it gave one.
                Button("Use Tag") { choose(service.cached(composed)?.tag ?? composed) }
                    // Return key; only enabled when the helper says the tag is valid.
                    .keyboardShortcut(.defaultAction).disabled(!(service.cached(composed)?.valid ?? false))
            }
        }
        // Space around the content and a fixed width.
        .padding(12).frame(width: 380)
        // On appearing, read the lists, fill from the current tag and check it.
        .onAppear { service.loadLists(); start(); service.ask(composed) }
        // Ask the helper whether the tag is valid every time it changes.
        .onChange(of: composed) { service.ask($0) }
    }

    /// The scrolling list of languages.
    @ViewBuilder private var languageList: some View {
        // Only once the lists have been read.
        if let lists = service.lists {
            // The matches for the search text.
            let found = LanguageTagComposer.search(lists, query)
            // A scrolling area, because there can be many languages.
            ScrollView {
                // Lazy: only the visible rows are built.
                LazyVStack(alignment: .leading, spacing: 0) {
                    // With no search text, offer Undetermined and the recent tags first.
                    if query.isEmpty {
                        // The first choice is "Undetermined" (code und).
                        row("Undetermined", "und", selected: false) { choose("und") }
                        // The recently used tags follow.
                        ForEach(service.recent, id: \.self) { recent in row("Recent", recent, selected: false) { choose(recent) } }
                    }
                    // One row for each match; `enumerated` supplies the position so the first match can show its full tags.
                    ForEach(Array(found.enumerated()), id: \.element.id) { position, item in
                        // The label: the name, plus the native name when it is different.
                        row(item.native.isEmpty || item.native == item.name ? item.name : "\(item.name) · \(item.native)",
                            // Selected when it is the chosen language and nothing else is chosen.
                            item.subtag, selected: item.subtag == language && script.isEmpty && region.isEmpty && variant.isEmpty) {
                            // Choosing it sets the language and clears the other parts.
                            language = item.subtag; script = ""; region = ""; variant = ""
                        }
                        // The best match shows its full tags (en-GB, pt-BR, zh-Hant) indented under it (#367).
                        // The best match shows its full tags (en-GB, pt-BR, zh-Hant) indented under it (#367).
                        // Only for the first match and only when searching.
                        if position == 0, !query.isEmpty {
                            // Each full tag under the language.
                            ForEach(LanguageTagComposer.tags(lists, under: item.subtag, matching: query)) { full in
                                // The same label rule: the name, with the native name after a dot when it differs.
                                row(full.native.isEmpty || full.native == full.name ? full.name : "\(full.name) · \(full.native)",
                                    // Choosing it fills in all parts.
                                    full.tag, selected: full.tag == composed, indent: 16) { apply(full.tag) }
                            }
                        }
                    }
                    // Say so when the search finds nothing.
                    if found.isEmpty { Text("No language matches.").foregroundStyle(.secondary).padding(.vertical, 4) }
                }
            }
            // A fixed height so the popover does not change size.
            .frame(height: 170)
        // The lists could not be read: show why.
        } else if let problem = service.listsProblem {
            // The lists could not be read: show the reason in red.
            Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout)
        // The lists have not arrived yet.
        } else {
            // A progress indicator while the helper reads the lists.
            ProgressView("Loading the language list…").frame(height: 60)
        }
    }

    /// The script, region and variant menus for the chosen language.
    @ViewBuilder private var partMenus: some View {
        // Only once the lists have been read.
        if let lists = service.lists {
            // The scripts that suit the language, split into common ones and the rest.
            let scripts = LanguageTagComposer.scripts(lists, for: language)
            // The regions that suit the language, split into common ones and the rest.
            let regions = LanguageTagComposer.regions(lists, for: language)
            // The script menu, bound to `script`.
            Picker("Script", selection: $script) {
                // "None" has an empty tag, meaning no script subtag.
                Text("None").tag("")
                // The scripts most used with this language come first.
                ForEach(scripts.first) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                // A line between the common scripts and the rest.
                Divider()
                // All the other scripts.
                ForEach(scripts.others) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
            }
            // The region menu, bound to `region`.
            Picker("Region", selection: $region) {
                // "None" has an empty tag, meaning no region subtag.
                Text("None").tag("")
                // The regions most used with this language come first.
                ForEach(regions.first) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                // A line between the common regions and the rest.
                Divider()
                // All the other regions.
                ForEach(regions.others) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
            }
            // The variants that can follow the tag chosen so far.
            let variants = LanguageTagComposer.variants(lists, after: LanguageTagComposer.compose(language: language, script: script, region: region))
            // Show the variant menu only when some variant applies to the chosen tag.
            if !variants.isEmpty {
                // The variant menu, bound to `variant`.
                Picker("Variant", selection: $variant) {
                    // "None" has an empty tag, meaning no variant subtag.
                    Text("None").tag("")
                    // One menu entry for each variant.
                    ForEach(variants) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                }
            }
        }
    }

    /// The tag the choices make, in words, or why it is not valid.
    @ViewBuilder private var readout: some View {
        // Nothing chosen yet.
        if composed.isEmpty {
            // Ask the person to choose.
            Text("Choose a language.").font(.callout).foregroundStyle(.secondary)
        // The helper has already checked this tag.
        } else if let check = service.cached(composed) {
            // A valid tag.
            if check.valid {
                // A green tick with the tag and its name.
                Label("\(check.tag ?? composed) · \(check.name ?? "")", systemImage: "checkmark.circle.fill")
                    .font(.callout).foregroundStyle(.green).accessibilityLabel("\(check.tag ?? composed), \(check.name ?? "")") // green, with the tag and its name spoken for VoiceOver
            // An invalid tag: show why in red.
            } else {
                // A red cross with the reason.
                Label(check.reason ?? "This is not a valid language tag.", systemImage: "xmark.circle.fill")
                    .font(.callout).foregroundStyle(.red) // red for an invalid tag
            }
        // The helper has not answered yet.
        } else {
            // Show the tag as composed, in grey.
            Text(composed).font(.callout.monospaced()).foregroundStyle(.secondary)
        }
    }

    /// One selectable row in the language list.
    /// - Parameters:
    ///   - title: the language name.
    ///   - code: the tag shown on the right.
    ///   - selected: true to show a tick.
    ///   - indent: extra left space for sub-tags.
    ///   - action: what choosing the row does.
    private func row(_ title: String, _ code: String, selected: Bool, indent: CGFloat = 0, action: @escaping () -> Void) -> some View {
        // The whole row is a button.
        Button(action: action) {
            // Name on the left, code and tick on the right.
            HStack {
                // The language name, shifted right for sub-tags.
                Text(title).lineLimit(1).padding(.leading, indent)
                // Pushes the code to the right.
                Spacer()
                // The code in a monospaced font.
                Text(code).foregroundStyle(.secondary).monospaced()
                // A tick for the chosen row.
                if selected { Image(systemName: "checkmark").accessibilityLabel("Selected") }
            }
            // Padding and a clickable area covering the whole row.
            .padding(.vertical, 3).contentShape(Rectangle())
        }
        // A plain button style so the row looks like a list row, not a push button.
        .buttonStyle(.plain)
    }
}

/// The list of a chapter's (or set's) names, each with a language, and buttons to add and remove names.
private struct ChapterNamesView: View {
    // The names, two-way bound: edits here change the caller's list.
    @Binding var names: [ChapterName]
    // True when they cannot be changed.
    var disabled = false

    /// Add an empty name in the first common language not already used.
    private func addName() {
        // The languages already used, in lower case.
        let used = Set(names.map { $0.language.lowercased() })
        // The first common language that is not used, or undetermined.
        let language = ChapterLanguages.common.map(\.code).first { !used.contains($0) } ?? "und"
        // Add the name. Both sides of the `?:` give the same value, so the condition has no effect.
        names.append(ChapterName(name: "", language: names.first?.language == "und" || names.isEmpty ? language : language))
    }

    // SwiftUI calls `body` to get the list's content.
    /// The list's content: one row per name and the Add Name button.
    var body: some View {
        // One column of name rows and the Add Name button.
        VStack(alignment: .leading, spacing: 4) {
            // One row for each name, by position, because names have no ids.
            ForEach(names.indices, id: \.self) { index in
                // The name box, the language field and the remove button side by side.
                HStack {
                    // The name field, bound safely by index (an index that has gone reads as empty).
                    TextField("Name", text: Binding(get: { names.indices.contains(index) ? names[index].name : "" },
                                                    set: { if names.indices.contains(index) { names[index].name = $0 } }))
                        // A bordered style and disabled state.
                        .textFieldStyle(.roundedBorder).disabled(disabled)
                        // The label VoiceOver reads; counted from 1.
                        .accessibilityLabel("Name \(index + 1)")
                    // The language field, bound by index with the same safe guard against a removed name.
                    LanguageTagField(language: Binding(get: { names.indices.contains(index) ? names[index].language : "und" },
                                                    set: { if names.indices.contains(index) { names[index].language = $0 } }),
                                  // Locked when the whole list is locked.
                                  disabled: disabled)
                    // Remove this name, guarded in case it has already gone.
                    Button { if names.indices.contains(index) { names.remove(at: index) } } label: { Image(systemName: "minus.circle") }
                        // A borderless icon button.
                        .buttonStyle(.borderless).disabled(disabled)
                        // The label VoiceOver reads; counted from 1.
                        .accessibilityLabel("Remove name \(index + 1)")
                }
            }
            // Add an empty name with the next unused common language.
            Button { addName() } label: { Label("Add Name", systemImage: "plus.circle") }
                // A borderless button, locked when the list is.
                .buttonStyle(.borderless).disabled(disabled)
                // The label VoiceOver reads.
                .accessibilityLabel("Add a name in another language")
        }
    }
}

/// The details pane: the chapter set's or the chapter's properties, edited in place.
private struct ChapterDetailView: View {
    // The model whose list is edited; observed so the pane refreshes.
    @ObservedObject var session: ChapterSession
    // The window's model, which holds the player.
    let model: ChapterEditorModel
    /// Observed so that picture numbers follow the player when its table has been read.
    // The video model whose picture table gives picture numbers; observed so numbers follow it once it has been read.
    @ObservedObject var video: TrimModel
    // Show times or picture numbers (kept in the settings).
    @AppStorage("chapterTimeUnit") private var unit = "time"

    // The player model of the window.
    private var player: ChapterPlayerModel { model.player }
    // True when picture numbers are chosen and available for this file.
    private var usesFrames: Bool { unit == "frames" && session.hasVideo && video.timeline != nil && player.source == session.source }

    /// The text for a time field.
    /// - Parameters:
    ///   - time: the time, or nil.
    ///   - end: true for an end time (the last picture, not the one after it).
    private func shown(_ time: ChapterTime?, end: Bool) -> String {
        // No time gives an empty text box.
        guard let time else { return "" }
        // Times in clock form unless picture numbers are in use.
        guard usesFrames else { return session.timeText(time) }
        // A picture number is counted from 1; an end is the last picture, so it is not increased.
        if case .frame(let number) = time { return String(end ? number : number + 1) }
        // Otherwise find the picture at that time; for an end step back a little so the last picture is found.
        guard let value = session.knownNs(time), let found = player.frame(atNanoseconds: end ? max(value - 500_000, 0) : value) else {
            // The picture is unknown, so show the clock time.
            return session.timeText(time)
        }
        // The found picture's number, counted from 1.
        return String(found.number + 1)
    }

    /// Turn typed text into a time.
    /// - Parameters:
    ///   - text: what was typed.
    ///   - end: true for an end time.
    /// - Returns: nil when the text is not a time; `.some(nil)` when an end was left empty (no end); `.some(time)` otherwise.
    private func parsed(_ text: String, end: Bool) -> ChapterTime?? {
        // Remove spaces at both ends.
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        // An empty end means "no end"; an empty start is not valid.
        if trimmed.isEmpty { return end ? .some(nil) : nil }
        // Picture-number mode: the text is a picture number counted from 1.
        if usesFrames {
            // A whole number inside the list of pictures.
            guard let number = Int(trimmed), let count = video.timeline?.count, (1...count).contains(number) else { return nil }
            // A start is the picture itself.
            if !end { return .some(.frame(number - 1)) }
            // An end before the last picture is the start of the next picture.
            if number < count { return .some(.frame(number)) }
            // For the last picture the end is the end of the file.
            // The exact end of the last picture, from `endTime` (whole nanoseconds, D-235).
            return .some(player.endTime())
        }
        // A clock time, parsed by `ChapterClock`.
        guard let value = ChapterClock.parse(trimmed) else { return nil }
        // A clock time in exact nanoseconds.
        return .some(.nanoseconds(value))
    }

    /// Puts two notes together, in order, leaving out one that is nil; nil when both are.
    private func joined(_ first: String?, _ second: String?) -> String? {
        // Only the notes that exist, separated by a space.
        let parts = [first, second].compactMap { $0 }
        // The notes joined by a space, or nil when neither exists (nothing to show).
        return parts.isEmpty ? nil : parts.joined(separator: " ")
    }

    /// A note under the time field when the time is not on a picture.
    private func hint(_ chapter: Chapter, _ time: ChapterTime?) -> String? {
        // Needs video, a time that is known, a picture there, and the player on this file.
        guard session.hasVideo, let time, let value = session.knownNs(time), let found = player.frame(atNanoseconds: value),
              // The second part of the guard: the player must hold the same file as this tab, otherwise its pictures are not this file's.
              player.source == session.source else { return nil }
        // A picture that is not exact needs a note.
        return found.exact ? nil : "This time is not on a picture. Use Snap to Picture in the checks to move it."
    }

    // SwiftUI calls `body` to get the pane's content.
    /// The details pane's content: a form for the selected set or chapter, or nothing when nothing is selected.
    var body: some View {
        // Only when something that exists is selected.
        if let path = session.selection, session.document.exists(path) {
            // Whether the selected set or chapter can be edited (read-only sets cannot).
            let editable = session.isEditable(path)
            // A form lays out labelled rows and sections.
            Form {
                // Say why a read-only set cannot be edited.
                if !editable, let reason = session.document.edition(path)?.readOnlyReason {
                    // A lock icon with the reason the set is read-only.
                    Section { Label(reason, systemImage: "lock").font(.callout) }
                }
                // The set's or the chapter's section.
                if path.isEdition { editionSection(path, editable) } else { chapterSections(path, editable) }
            }
            // The grouped form look used in macOS settings.
            .formStyle(.grouped)
            // A new identity for each row so the fields reset when the selection changes.
            .id(path.id)
        // Nothing is selected, or the selection no longer exists.
        } else {
            // A centred hint asking the person to choose something.
            VStack { Spacer(); Text("Choose a chapter set or a chapter to see its details.").foregroundStyle(.secondary); Spacer() }
                // Use the full width so the hint is centred.
                .frame(maxWidth: .infinity)
        }
    }

    /// Builds the section for a chapter set (a Matroska edition).
    /// - Parameters:
    ///   - path: the set.
    ///   - editable: false for a read-only set.
    @ViewBuilder
    // A `@ViewBuilder` function can list several views as its result.
    /// The form sections for one chapter set (names, flags, UID); `editable` is false for a read-only set.
    private func editionSection(_ path: ChapterPath, _ editable: Bool) -> some View {
        // The set, or an empty one.
        let edition = session.document.edition(path) ?? ChapterEdition()
        // The first section: flags, UID and order.
        Section("Chapter set") {
            // The default toggle; turning it on makes this set the default.
            Toggle("Default", isOn: Binding(get: { edition.isDefault }, set: { if $0 { session.makeDefault(path.edition) } }))
                // It cannot be turned off here: turning another on does that.
                .disabled(!editable || edition.isDefault)
            // The hidden flag: a hidden set is not shown in the player's chapter menu.
            Toggle("Hidden", isOn: Binding(get: { edition.hidden },
                                           // One undo step named "Hide Chapter Set".
                                           set: { value in session.change("Hide Chapter Set") { $0.updateEdition(path.edition) { $0.hidden = value } } }))
                // Locked for a read-only set.
                .disabled(!editable)
            // Ordered sets cannot be changed here.
            LabeledContent("Ordered", value: edition.ordered ? (editable ? "Yes (plays in the order listed)" : "Yes (cannot be changed here)") : "No")
            // A row with the set's UID and a button to make a new one.
            uidRow("UID", edition.uid, path, editable)
            // The two move buttons side by side.
            HStack {
                // Move the set up; not for the first.
                Button("Move Up") { session.moveEdition(path.edition, by: -1) }.disabled(!editable || path.edition == 0)
                // Move the set down; not for the last.
                Button("Move Down") { session.moveEdition(path.edition, by: 1) }
                    // Not past the last set.
                    .disabled(!editable || path.edition >= session.document.editions.count - 1)
            }
        }
        // The set's own names, in any language.
        Section("Names of the set") { ChapterNamesView(names: session.namesBinding(path), disabled: !editable) }
    }

    /// Builds the sections for a chapter: times, picture, flags, identifiers and names.
    /// - Parameters:
    ///   - path: the chapter.
    ///   - editable: false for a read-only chapter.
    @ViewBuilder
    // A `@ViewBuilder` function can list several views as its result.
    /// The form sections for one chapter (names, times, flags, picture, UID, play order); `editable` is false for a read-only chapter.
    private func chapterSections(_ path: ChapterPath, _ editable: Bool) -> some View {
        // The chapter, or an empty one.
        let chapter = session.document.chapter(at: path) ?? Chapter()
        // True when the player shows this file and is ready.
        let live = player.source == session.source && player.isReady
        // The times section.
        Section("Start and end") {
            // Offer picture numbers when the file has video and a picture table.
            if session.hasVideo && video.timeline != nil {
                // A segmented choice between clock time and picture number, shown only when picture numbers can be used.
                Picker("Show as", selection: $unit) {
                    // Clock time.
                    Text("Time").tag("time")
                    // Picture number (the number of the video picture, counted from 1).
                    Text("Picture number").tag("frames")
                }
                // A segmented control (side by side buttons).
                .pickerStyle(.segmented)
            }
            // The start field.
            ChapterTimeField(title: usesFrames ? "Start (picture number)" : "Start", text: shown(chapter.start, end: false),
                             // The hint (not on a picture) and the read-only state.
                             hint: joined(hint(chapter, chapter.start), usesFrames ? nil : session.roundingNote(chapter.start)), readOnly: !editable,
                             // The empty-box example has the same decimal places as the times shown.
                             example: session.lengthText(0),
                             // Called when the person commits the text.
                             commit: { text in
                                 // Stop if the text is not a time.
                                 guard let value = parsed(text, end: false), let time = value else { return false }
                                 // Change the start as one undo step.
                                 session.setTimes(path, start: time, name: "Set Chapter Start")
                                 // Tell the field the text was accepted.
                                 return true
                             },
                             // Set from the player when it is ready.
                             setFromPlayer: live ? { if let time = player.startTime() { session.setTimes(path, start: time, name: "Set Chapter Start") } } : nil)
                // One field per chapter and per unit, so an edit still pending can only reach the chapter it was typed for (D-237).
                .id("start-\(usesFrames)-\(String(describing: path))")
            // The end field; an empty end is allowed and means "until the next chapter".
            ChapterTimeField(title: usesFrames ? "End (last picture)" : "End", text: shown(chapter.end, end: true),
                             // The note that the output rounds the end; an empty end is allowed.
                             hint: usesFrames ? nil : session.roundingNote(chapter.end), readOnly: !editable, allowsNone: true,
                             // The empty-box example has the same decimal places as the times shown.
                             example: session.lengthText(0),
                             // Called when the person commits the text.
                             commit: { text in
                                 // Reject text that is not a time (an empty end is a valid answer, `.some(nil)`).
                                 guard let value = parsed(text, end: true) else { return false }
                                 // Change the end as one undo step.
                                 session.setTimes(path, end: .some(value), name: "Set Chapter End")
                                 // Tell the field the text was accepted.
                                 return true
                             },
                             // Set from the player when ready.
                             setFromPlayer: live ? { if let time = player.endTime() { session.setTimes(path, end: .some(time), name: "Set Chapter End") } } : nil)
                // The same for the end field.
                .id("end-\(usesFrames)-\(String(describing: path))")
        }
        // The picture section (defined elsewhere): choose, show and remove the chapter's picture.
        ChapterPictureSection(session: session, path: path, editable: editable, useShownFrame: live ? { model.useShownFrame(session) } : nil)
        // The flags section.
        Section("Flags") {
            // Enabled: a disabled chapter is skipped by players.
            Toggle("Enabled", isOn: Binding(get: { chapter.enabled },
                                            // One undo step named "Enable Chapter".
                                            set: { value in session.change("Enable Chapter") { $0.update(path) { $0.enabled = value } } }))
                // Locked for a read-only chapter.
                .disabled(!editable)
            // Hidden: a hidden chapter is not shown in the player's chapter list.
            Toggle("Hidden", isOn: Binding(get: { chapter.hidden },
                                           // One undo step named "Hide Chapter".
                                           set: { value in session.change("Hide Chapter") { $0.update(path) { $0.hidden = value } } }))
                // Locked for a read-only chapter.
                .disabled(!editable)
        }
        // In an ordered set the order is the play order, so the chapter can be moved up or down.
        if session.document.edition(path)?.ordered == true {
            Section("Play order") { // a form section shown only for chapters of an ordered set
                // The two move buttons side by side.
                HStack {
                    Button("Move Up") { session.moveChapter(path, by: -1) }.disabled(!session.canMoveChapter(path, by: -1)) // moves the chapter one place earlier; greyed when it cannot move that way
                    Button("Move Down") { session.moveChapter(path, by: 1) }.disabled(!session.canMoveChapter(path, by: 1)) // moves the chapter one place later; greyed when it cannot move that way
                }
            }
        }
        // The identifiers section: numbers that identify the chapter in Matroska.
        Section("Identifiers") {
            // The chapter's own UID.
            uidRow("UID", chapter.uid, path, editable)
            // The segment UID (for chapters in another file), read-only.
            LabeledContent("Segment UID") { Text(chapter.segmentUid ?? "None").textSelection(.enabled).foregroundStyle(.secondary) }
            // The UID of an edition in another segment, for linked chapters.
            LabeledContent("Segment edition UID") {
                // Shown as plain text, selectable.
                Text(chapter.segmentEditionUid.map(String.init) ?? "None").textSelection(.enabled).foregroundStyle(.secondary)
            }
        }
        // The chapter's names, in any language.
        Section("Names") { ChapterNamesView(names: session.namesBinding(path), disabled: !editable) }
    }

    // A row showing a UID with a button to make a new one.
    /// A labelled row showing a UID and a "New UID" button; the button is greyed when the row is read-only.
    private func uidRow(_ title: String, _ uid: UInt64, _ path: ChapterPath, _ editable: Bool) -> some View {
        // A labelled row.
        LabeledContent(title) {
            // The UID text and the button side by side.
            HStack {
                // A UID of 0 means none has been given yet.
                Text(uid == 0 ? "None yet" : String(uid)).textSelection(.enabled).foregroundStyle(.secondary).lineLimit(1)
                // Give this chapter or set a new unique UID.
                Button("New UID") { session.newUID(path) }.disabled(!editable)
            }
        }
    }
}

// MARK: - The checks

/// The checks pane: a summary, and the list of problems, what the output format cannot keep, and notes.
private struct ChapterChecksView: View {
    // The model whose problems are listed; observed so the list refreshes.
    @ObservedObject var session: ChapterSession
    // The window's model, which holds the player (some fixes need it).
    let model: ChapterEditorModel
    // Hidden, only the heading and the summary stay, so that an error is never out of sight (D-139).
    /// Hidden, only the heading and the summary stay, so that an error is never out of sight (D-139).
    // True when only the heading and summary show.
    let hidden: Bool
    // Called to hide or show the list.
    let toggle: () -> Void

    // A one-line summary of the counts.
    /// A one-line summary of the problem counts, such as "2 errors (they stop Save), 1 warning".
    private var summary: String {
        // How many problems are errors (errors stop Save).
        let errors = session.problems.filter(\.isError).count
        // Everything that is not an error is a warning.
        let warnings = session.problems.count - errors
        // No problems at all.
        if errors == 0 && warnings == 0 { return "No problems found." }
        // Join the parts that are not nil with a comma.
        return [errors > 0 ? "\(errors) error\(errors == 1 ? "" : "s") (they stop Save)" : nil,
                warnings > 0 ? "\(warnings) warning\(warnings == 1 ? "" : "s")" : nil].compactMap { $0 }.joined(separator: ", ")
    }

    // The Show/Hide button, shared by both layouts.
    /// The Show/Hide Checks button, used by both the collapsed line and the full list.
    private var toggleButton: some View {
        // The label says what pressing it will do.
        Button(hidden ? "Show Checks" : "Hide Checks", action: toggle)
            // A small button.
            .controlSize(.small)
            // The tooltip explains the purpose.
            .help(hidden ? "Show the list of problems" : "Give the player the room. The summary stays.")
    }

    // SwiftUI calls `body` to get the pane's content.
    /// The checks pane's content: one line when hidden, the full list otherwise.
    var body: some View {
        // Hidden: only one line (heading, summary, button) so an error is never out of sight.
        if hidden {
            // Heading, summary and button on one line, aligned on the first line of text.
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                // The heading.
                Text("Checks").font(.headline)
                // The summary, red when there are errors.
                Text(summary).font(.caption).foregroundStyle(session.hasErrors ? Color.red : Color.secondary)
                    // The summary may use two lines.
                    .lineLimit(2)
                // An elastic gap that pushes the button to the right.
                Spacer(minLength: 4)
                // The Show Checks button.
                toggleButton
            }
            // The line uses the full width.
            .frame(maxWidth: .infinity, alignment: .leading)
        // Not hidden: show the full list.
        } else {
            // The full list of problems, losses and notes.
            list
        }
    }

    // The full list: heading, summary, then the problems, what the format cannot keep, and the notes.
    /// The full list: heading, summary, the problems, what the output format cannot keep, and the helper's notes.
    private var list: some View {
        // One column.
        VStack(alignment: .leading, spacing: 4) {
            // The heading and the button on one line.
            HStack(alignment: .firstTextBaseline) {
                // The heading.
                Text("Checks").font(.headline)
                // An elastic gap that pushes the button to the right.
                Spacer(minLength: 4)
                // The Hide Checks button.
                toggleButton
            }
            // The summary line.
            Text(summary).font(.caption).foregroundStyle(.secondary)
            // The per-file choice about pictures for chapters without one, for a video file that can keep them (D-370, D-373).
            if ChapterPictureSettings.offersChoice(output: session.output, hasVideo: session.hasVideo) {
                // On or off for this file only; matching the setting clears the choice, so nothing is remembered for other files.
                Toggle("Make pictures for chapters without one (this file)", isOn: Binding(
                    get: { session.makesPictures },
                    set: { value in
                        session.pictureChoice = value == ChapterPictureSettings.automatic ? nil : value
                        // The check promises the count and the size, so it is asked again.
                        Task { await session.check() }
                    }))
                    .controlSize(.small).font(.caption)
                    .help("Applies to this file only. Pictures already there are kept. About 0.3 MB each.")
            }
            // A scrolling area, because there can be many problems.
            ScrollView {
                // One column of rows.
                VStack(alignment: .leading, spacing: 6) {
                    // One row for each problem.
                    ForEach(session.problems) { problem in
                        // Icon, message and an optional fix button.
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            // A red octagon for an error, an orange triangle for a warning.
                            Image(systemName: problem.isError ? "xmark.octagon.fill" : "exclamationmark.triangle.fill")
                                // Colour matches the icon, and VoiceOver skips the icon (the label below says it).
                                .foregroundStyle(problem.isError ? .red : .orange).accessibilityHidden(true)
                            // The problem's text; it may wrap onto several lines.
                            Text(problem.message).font(.callout).fixedSize(horizontal: false, vertical: true)
                            // An elastic gap that pushes the button to the right.
                            Spacer(minLength: 4)
                            // If the problem has a fix.
                            if let title = problem.fixTitle {
                                // A button that applies the safe fix the problem offers.
                                Button(title) { session.fix(problem, player: model.player) }
                                    // A small button.
                                    .controlSize(.small)
                                    // The label VoiceOver reads, naming the fix and the problem.
                                    .accessibilityLabel("Fix: \(title). \(problem.message)")
                            }
                        }
                        // The whole row can be clicked.
                        .contentShape(Rectangle())
                        // Click selects the place of the problem.
                        .onTapGesture { if let place = problem.location, session.document.exists(place) { session.selection = place } }
                        // Keep the row's parts together as one element for VoiceOver.
                        .accessibilityElement(children: .contain)
                        // The label VoiceOver reads: "Error" or "Warning", then the message.
                        .accessibilityLabel("\(problem.isError ? "Error" : "Warning"): \(problem.message)")
                    }
                    // What the output format cannot keep, as a second group.
                    if !session.losses.isEmpty {
                        // The group's heading.
                        Text("What \(ChapterOutput.marksName(session.output)) cannot keep").font(.subheadline.bold()).padding(.top, 4)
                        // One entry for each detail that would be lost or changed.
                        ForEach(session.losses) { item in
                            // Icon and text side by side.
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                // An icon for how serious the loss is; VoiceOver skips it.
                                Image(systemName: item.severity.symbol).foregroundStyle(.secondary).accessibilityHidden(true)
                                // The detail above, and its effect below.
                                VStack(alignment: .leading, spacing: 0) {
                                    // The detail, and its value if any.
                                    Text(LossNotice.displayed(item.detail + (item.value.isEmpty ? "" : ": \(item.value)"))).font(.callout)
                                    // What happens to this detail in the output file.
                                    Text(LossNotice.displayed(item.effect)).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                            // One element for VoiceOver.
                            .accessibilityElement(children: .ignore)
                            // The label VoiceOver reads.
                            .accessibilityLabel(LossNotice.spoken(item))
                        }
                    }
                    // The helper's informational notes.
                    ForEach(Array(session.notes.enumerated()), id: \.offset) { _, note in
                        // One small note each.
                        Label(note, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                    }
                }
                // Use the full width.
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

// MARK: - The four panes

/// The chapter list above the details on the left; the player above the checks on the right (D-139). The left column,
/// the details and the checks keep the size the person gave them; the player takes every other point.
struct ChapterEditorPanes<Chapters: View, Details: View, Player: View, Checks: View>: View {
    let listHidden: Bool // true when the left column (chapter list and details) is folded away
    let checksHidden: Bool // true when the checks under the player are folded to their heading
    /// Changed when the remembered sizes were reset, so that they are read again.
    var generation = 0 // bumped to make PaneSplit read its remembered sizes again after a reset
    @ViewBuilder let chapters: () -> Chapters // builds the chapter tree view
    @ViewBuilder let details: () -> Details // builds the details pane
    @ViewBuilder let player: () -> Player // builds the player
    @ViewBuilder let checks: () -> Checks // builds the checks pane

    /// The two nested splits: list column beside (player over checks), with the chapter list over the details on the left.
    var body: some View {
        // The outer split puts the left column beside the right column; sideFirst: true means the first content block is the main one.
        PaneSplit(.sideBySide, rule: PaneLayout.listColumn, sideFirst: true, state: listHidden ? .hidden : .shown,
                  label: "Divider between the chapter list and the player", generation: generation) {
            // The right column: the player with the checks stacked under it, which can be collapsed to a heading.
            PaneSplit(.stacked, rule: PaneLayout.checks, sideFirst: false, state: checksHidden ? .collapsed : .shown,
                      label: "Divider between the player and the checks", generation: generation) {
                // The main (first) block of the right split: the player.
                player()
            } side: { // `side:` is the trailing-closure label for the second block of this split.
                // The checks pane, under the player.
                checks()
            }
        } side: { // `side:` for the outer split: the left column.
            // The left column: the chapter list above the details.
            PaneSplit(.stacked, rule: PaneLayout.details, sideFirst: false,
                      label: "Divider between the chapter list and the details", generation: generation) {
                // The main block of the left split: the chapter tree.
                chapters()
            } side: { // `side:` for the left split: the details pane.
                // The details pane, under the tree.
                details()
            }
        }
    }
}

// MARK: - Bulk changes

/// The questions for Generate, Renumber and Additional Modifications. The worker does the change.
private struct ChapterBulkSheet: View {
    @ObservedObject var session: ChapterSession // the tab being edited, observed so the sheet follows it
    let request: ChapterBulkRequest // which change was asked for and which chapter was selected
    let close: () -> Void // called to close the sheet

    @State private var kind: ChapterBulkKind // the change chosen in the menu, starting from the requested one
    @State private var inside = false // "Apply to" choice: false for the whole set, true for inside the selected chapter
    @State private var offset = "0" // shift amount in seconds, as typed (a comma is accepted as the decimal mark)
    @State private var stretchBy = "factor" // "factor" or "length": how the stretch is given
    @State private var factor = "1.001" // the stretch factor, as typed
    @State private var newLength = "" // the new total length, as typed (h:mm:ss)
    @State private var language = "en" // language tag for the Language change and for Generate
    @State private var pattern = "Chapter {n}" // name pattern; {n} is the position, {nn} two digits, {nnn} three
    @State private var generateBy = "step" // "step" or "parts": how Generate divides the chapter
    @State private var minutes = "5" // the step length in minutes, as typed
    @State private var parts = "4" // the number of equal parts, as typed
    @State private var working = false // true while the worker is running the change
    @State private var problem = "" // the refusal message shown in red; empty when there is none

    /// Sets up the sheet's state from the request: Generate and Renumber start with "Inside the selected chapter" chosen.
    init(session: ChapterSession, request: ChapterBulkRequest, close: @escaping () -> Void) {
        self.session = session // keep the tab
        self.request = request // keep the request
        self.close = close // keep the close closure
        // `_kind` is the State property wrapper's storage; its initial value is the requested change.
        _kind = State(initialValue: request.kind)
        // Generate and Renumber work on a chapter's children, so they begin in "inside" mode.
        _inside = State(initialValue: request.kind == .generate || request.kind == .renumber)
    }

    // Sorting by start time is not offered for an ordered set: its stored order is its play order (D-278).
    /// The changes offered in the menu; Sort is left out for an ordered set.
    private var chosenKinds: [ChapterBulkKind] {
        // The set the sheet works on (the first one when nothing is selected).
        let orderedSet = session.document.edition(request.selection ?? ChapterPath(edition: 0))?.ordered == true
        // Ordered sets keep their stored order as their play order, so Sort is left out of their menu (D-278).
        return orderedSet ? [.shift, .stretch, .language, .rename] : [.shift, .stretch, .language, .rename, .sort]
    }
    private var fixedKind: Bool { request.kind == .generate || request.kind == .renumber } // Generate and Renumber have no menu: the kind is fixed by how the sheet was opened
    private var selectedChapter: ChapterPath? { request.selection.flatMap { $0.isEdition ? nil : $0 } } // the chapter the request selected, or nil when a set (or nothing) was selected

    /// Checks the typed values, builds the worker job and runs it; a refused value shows a message and nothing changes.
    private func run() {
        // Use the selected path, else the first set; with no sets at all there is nothing to change.
        guard let selection = request.selection ?? (session.document.editions.isEmpty ? nil : ChapterPath(edition: 0)) else {
            problem = "There is no chapter set to change." // the refusal shown in the sheet
            return // stop without sending anything to the worker
        }
        // The change works inside a chapter only when that is chosen (or fixed) and a chapter is actually selected.
        let useChapter = (fixedKind || inside) && selectedChapter != nil
        // The job with a default action that each case below overwrites; the path points at the chapter's children, or is empty for the whole set.
        var job = ChapterModifyJob(document: session.document, action: "sort", edition: selection.edition,
                                   path: useChapter ? selection.chapter : [])
        // Build the rest of the job according to the chosen change.
        switch kind {
        case .shift: // shift every time by an offset
            // Accept a comma as the decimal mark, require a finite number and refuse absurd values (an offset of 10 million seconds or more).
            guard let seconds = Double(offset.replacingOccurrences(of: ",", with: ".")), seconds.isFinite, abs(seconds) < 1e7 else {
                problem = "Enter the shift in seconds, such as 2.5 or -1." // the refusal for a bad shift
                return // stop without sending anything to the worker
            }
            job.action = "shift" // the worker action name
            // The worker takes milliseconds, so seconds are multiplied by 1000.
            job.offsetMs = seconds * 1000
        case .stretch: // stretch or squeeze all times
            job.action = "stretch" // the worker action name
            // The factor can be typed directly, or worked out from a wanted new length.
            if stretchBy == "factor" {
                // A factor must be a finite number above zero.
                guard let value = Double(factor.replacingOccurrences(of: ",", with: ".")), value > 0, value.isFinite else {
                    problem = "Enter a factor above zero, such as 1.001." // the refusal for a bad factor
                    return // stop without sending anything to the worker
                }
                // Sent as text (comma turned into a point) so the worker can read it exactly.
                job.factor = factor.replacingOccurrences(of: ",", with: ".")
            } else {
                // The new length must parse as a time and the file's own length must be known and above zero.
                guard let wanted = ChapterClock.parse(newLength), wanted > 0, let length = session.info?.duration, length > 0 else {
                    problem = "Enter the new length as hours:minutes:seconds, with up to nine decimal places, such as 1:30:00.000." // the refusal for a bad length
                    return // stop without sending anything to the worker
                }
                // The factor is sent as a fraction "wanted/length" in nanoseconds, so the worker can work it out exactly with no rounding on this side.
                job.factor = "\(wanted)/\(length)"
            }
        case .language: // set every name's language
            // The tag must be one the app (or the worker) accepts as valid.
            guard ChapterLanguages.isValid(language) else { problem = "That is not a language in the list."; return }
            job.action = "language" // the worker action name
            job.language = language // the tag to write on every name
        // Rename and Renumber use the same worker action.
        case .rename, .renumber:
            job.action = "renumber" // the worker action name
            job.pattern = pattern // the pattern with {n} placeholders
        case .sort: // sort by start time
            job.action = "sort" // the worker action name
        case .generate: // add evenly spaced sub-chapters inside the chosen chapter
            // A chapter must be selected: sub-chapters need a parent that has an end time.
            guard selectedChapter != nil else { problem = "Choose the chapter to add sub-chapters to."; return }
            job.action = "generate" // the worker action name
            job.pattern = pattern // the name pattern for the new chapters
            // An invalid tag falls back to "und" (undetermined) rather than refusing.
            job.language = ChapterLanguages.isValid(language) ? language : "und"
            // With a video file open, the helper lines the new times up with its pictures; the first-frames job sends the path the same way.
            if session.hasVideo { job.source = session.source.path }
            // Either a fixed step in minutes or a number of equal parts.
            if generateBy == "step" {
                // The step must be a number above zero.
                guard let value = Double(minutes.replacingOccurrences(of: ",", with: ".")), value > 0 else {
                    problem = "Enter the step in minutes, such as 5." // the refusal for a bad step
                    return // stop without sending anything to the worker
                }
                // The worker takes milliseconds, so minutes are multiplied by 60,000.
                job.stepMs = value * 60_000
            } else {
                // Parts must be a whole number from 1 to 10000, so a typing slip cannot create millions of chapters.
                guard let count = Int(parts), (1...10_000).contains(count) else { problem = "Enter a number of parts from 1 to 10000."; return }
                job.parts = count // the number of equal parts
            }
        }
        working = true // show the progress spinner and disable Apply
        problem = "" // clear an old refusal
        // Run the job without blocking the screen.
        Task {
            // The session runs the worker and makes the result one undo step named after the change; it returns a message on failure or nil.
            let failure = await session.runBulk(job, name: kind.title)
            working = false // work is over
            // A failure stays on the sheet for the person to read; success closes it.
            if let failure { problem = failure } else { close() }
        }
    }

    /// The sheet's layout: a title, the change picker, the inputs for that change, any refusal message and the buttons.
    var body: some View {
        VStack(alignment: .leading, spacing: 12) { // the whole sheet is one column
            // The title: the fixed kind's own title, or the general one when a menu follows.
            Text(fixedKind ? request.kind.title : "Additional Modifications").font(.headline)
            // Only sheets opened from the menu offer a choice of change.
            if !fixedKind {
                // The menu of changes allowed for this set.
                Picker("Change", selection: $kind) { ForEach(chosenKinds) { Text($0.title).tag($0) } }
                // "Apply to" is offered only when a chapter is selected.
                if selectedChapter != nil {
                    Picker("Apply to", selection: $inside) { // whole set or inside the selected chapter
                        Text("The whole chapter set").tag(false) // choice for the whole set
                        Text("Inside the selected chapter").tag(true) // choice for the selected chapter's children
                    }
                    .pickerStyle(.radioGroup) // radio buttons so both choices are visible
                }
            }
            // The inputs change with the chosen change; Group lets one modifier style them all.
            Group {
                // Choose the inputs that fit the change.
                switch kind {
                case .shift: // shift
                    TextField("Move every time by (seconds, negative for earlier)", text: $offset) // a text box for the offset in seconds
                case .stretch: // stretch
                    Picker("By", selection: $stretchBy) { Text("A factor").tag("factor"); Text("Fit a new length").tag("length") } // choose between giving a factor and fitting a new length
                        .pickerStyle(.segmented) // a segmented control
                    if stretchBy == "factor" { // the box shown depends on the choice
                        TextField("Multiply every time by", text: $factor) // a text box for the factor
                    } else {
                        TextField("New length of the file (h:mm:ss, up to nine decimal places)", text: $newLength) // a text box for the new length
                    }
                case .language: // language
                    HStack { Text("Language of every name"); LanguageTagField(language: $language) } // the language tag box next to its label
                case .rename, .renumber: // rename and renumber share the same inputs
                    TextField("Name pattern", text: $pattern) // the name pattern
                    Text("{n} is the position, {nn} with two digits, {nnn} with three. Only the first name of each chapter is renamed.") // explains the placeholders
                        .font(.caption).foregroundStyle(.secondary) // small grey text
                case .sort: // sort
                    Text("Puts the chapters of each list in order of their start times.").foregroundStyle(.secondary) // explains what sort does; there is nothing to type
                case .generate: // generate
                    Picker("Make", selection: $generateBy) { Text("One every").tag("step"); Text("Equal parts").tag("parts") } // choose between a step length and a number of parts
                        .pickerStyle(.segmented) // a segmented control
                    // One box or the other, matching the choice.
                    if generateBy == "step" { TextField("Step in minutes", text: $minutes) } else { TextField("Number of parts", text: $parts) }
                    TextField("Name pattern", text: $pattern) // the name pattern for the new chapters
                    HStack { Text("Language of the names"); LanguageTagField(language: $language) } // the language of the new names
                    Text("The chapter needs an end time. Existing sub-chapters stay.").font(.caption).foregroundStyle(.secondary) // a reminder that the chapter needs an end time
                }
            }
            .textFieldStyle(.roundedBorder) // bordered text boxes for every field in the group
            // The refusal message, in red, with a warning icon.
            if !problem.isEmpty { Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout) }
            HStack { // the button row
                if working { ProgressView().controlSize(.small) } // progress spinner while the worker runs
                Spacer() // pushes the buttons right
                Button("Cancel", action: close).keyboardShortcut(.cancelAction) // Cancel closes the sheet; it is also bound to Escape
                Button("Apply", action: run).keyboardShortcut(.defaultAction).disabled(working) // Apply runs the change; it is also bound to Return and greyed while working
            }
        }
        .padding(18) // space around the whole sheet
        .resizableSheet(minWidth: 440, minHeight: 320, autosaveName: "chapterBulk") // a resizable sheet with a remembered size (autosaveName), as other sheets do
    }
}

// MARK: - The window

/// The chapter editor sheet. Open it with `ChapterTarget`; `finish` is called once when it closes.
struct ChapterEditorView: View {
    @StateObject private var model: ChapterEditorModel // created once for the sheet's lifetime and shared with the body
    let finish: (ChapterOutcome) -> Void // called once when the sheet closes, with how it ended

    /// Creates the model for the target; the sheet's lifetime owns it.
    init(target: ChapterTarget, finish: @escaping (ChapterOutcome) -> Void) {
        // StateObject(wrappedValue:) creates the model once; the underscore sets the wrapper's storage.
        _model = StateObject(wrappedValue: ChapterEditorModel(target: target))
        self.finish = finish // keep the closure that reports the outcome
    }

    /// The sheet's content: the body view, started and shut down with the sheet.
    var body: some View {
        // The body for the model's active tab.
        ChapterEditorBody(model: model, session: model.active, finish: finish)
            // Read the file when the sheet appears.
            .task { await model.start() }
            // Stop everything running when the sheet closes.
            .onDisappear { model.shutdown() }
    }
}

/// How big the editor opens, kept here so that the layout test uses the same numbers (D-136, D-139): at least the size
/// the sheet had before it could be resized, about 80% of the visible screen, and at most 2800 × 1700 points.
enum ChapterEditorOpening {
    static let minimum = CGSize(width: 1000, height: 760) // smallest the sheet may be, in points
    static let ideal = CGSize(width: 1100, height: 760) // size it opens at when no size was remembered
    static let screenShare: CGFloat = 0.8 // share of the visible screen the default size takes
    static let largest = CGSize(width: 2800, height: 1700) // largest the default size may be, in points
}

/// The editor's content for one tab: header, panes, footer and the actions behind every button.
struct ChapterEditorBody: View {
    @ObservedObject var model: ChapterEditorModel // the shared model of all tabs
    @ObservedObject var session: ChapterSession // this tab
    let finish: (ChapterOutcome) -> Void // called once, when the sheet ends

    @Environment(\.paneStore) private var store // where the remembered pane sizes and choices are stored
    /// Not remembered: the editor always opens with the list, because that is where most editing is done.
    @State private var listHidden = false // the chapter list column is shown at first
    /// What this window shows; nil until it is changed here, so that the remembered choice is used.
    @State private var checksChoice: Bool? // a choice made in this window only; nil means "use the remembered setting"
    @State private var layoutGeneration = 0 // bumped on reset so the panes re-read their sizes

    private var checksHidden: Bool { checksChoice ?? PaneLayout.checksHidden(in: store) } // this window's choice if there is one, otherwise the remembered one

    /// Stores the model, the tab, the finish closure and whether the list starts hidden.
    init(model: ChapterEditorModel, session: ChapterSession, finish: @escaping (ChapterOutcome) -> Void, listHidden: Bool = false) {
        self.model = model // keep the model
        self.session = session // keep the tab
        self.finish = finish // keep the finish closure
        _listHidden = State(initialValue: listHidden) // the starting state of the list column
    }

    /// Shows or hides the checks pane, and remembers the choice.
    private func toggleChecks() {
        let hidden = !checksHidden // the new state is the opposite of the current one
        checksChoice = hidden // this window uses it at once
        store.set(hidden, forKey: PaneLayout.checksHiddenKey) // and the setting keeps it for later editors
    }

    /// Hide or show the chapter list and details. A field being typed in is left first, so that it keeps what was typed:
    /// the list takes effect on the next turn, after the field has had its say.
    private func toggleList() {
        // If a text field has the keyboard, take it away first so its typed text is committed before the list disappears.
        if NSApp.keyWindow?.firstResponder is NSTextView { NSApp.keyWindow?.makeFirstResponder(nil) }
        // Toggle on the next turn of the main loop, after the field has applied its text.
        DispatchQueue.main.async { listHidden.toggle() }
    }

    /// Puts every pane back to its default size and shows the list and the checks again.
    private func resetLayout() {
        PaneLayout.resetAll(in: store) // forget all the remembered pane sizes
        checksChoice = nil // use the remembered checks setting again
        listHidden = false // show the chapter list
        layoutGeneration += 1 // make the panes read their sizes again
    }

    private var undoManager: UndoManager { session.undoManager } // this tab's own undo manager, so Undo in one tab never touches another

    private var player: ChapterPlayerModel { model.player } // the player shared by all tabs
    private var isOutput: Bool { if case .newOutput = session.purpose { return true } else { return false } } // true when the editor chooses chapters for a new output file
    private var outputName: String { if case .newOutput(let format) = session.purpose { return format } else { return "" } } // the output format name for the header, or empty for an in-place edit

    // MARK: Actions

    /// Closes the editor, asking first if a change would be lost; refused while a save or use-check is running.
    private func close() {
        guard !model.anyLocked else { return }   // only a save, or the check before using the list, blocks closing
        // Ask only when some tab has unsaved changes.
        if model.anyDirty {
            let alert = NSAlert() // a native macOS alert
            alert.messageText = "Close the chapter editor?" // the question
            alert.informativeText = "Your chapter changes have not been saved. They are lost if you close now." // says plainly that the changes are lost
            alert.addButton(withTitle: "Keep Editing") // the safe choice comes first, so it is the default button
            alert.addButton(withTitle: "Close Without Saving").hasDestructiveAction = true // the second button is marked as destructive
            // Go on only if the second button (Close Without Saving) was pressed.
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        // Tell the caller: closed with nothing saved, or the files that were saved.
        finish(model.savedFiles.isEmpty ? .closed : .saved(model.savedFiles))
    }

    /// Saves the current tab's chapters into a checked copy that replaces the file, then reloads and activates it.
    private func save() {
        Task { // run without blocking the screen
            // save() returns true on success.
            if await session.save() {
                model.noteSaved(session) // remember the file as saved, so closing reports it
                model.activate(session) // make this tab the active one
            }
        }
    }

    /// Finishes the editor for a remux: with the file's own chapters, or the checked chosen list.
    private func use(own: Bool) {
        Task { // run without blocking the screen
            if own { // the person chose the file's own chapters
                finish(.use(nil, pictures: session.pictureChoice)) // report that no list is chosen (nil)
                return // nothing more to do
            }
            // Run the check that is needed before using the list; nil means it failed or was refused.
            guard let reply = await session.approve(goOnTitle: "Use These Chapters") else { return }
            // Chapters equal to the file's own are not sent: the remux then copies them as it always did.
            if reply.document == session.fileDocument { finish(.use(nil, pictures: session.pictureChoice)); return }
            // The pictures are copied into a folder that outlives this editor (its own folder is deleted when it closes), or the remux would find none.
            guard let kept = ChapterPictureFolder.preserve(reply.document, from: session.pictureFolder) else {
                session.messageIsError = true
                session.message = "The chapter pictures could not be kept for the remux, so the chapters were not used. Try again."
                return
            }
            finish(.use(kept, pictures: session.pictureChoice))
        }
    }

    /// Asks before undoing every change in this window, then goes back to the file's own list (an undo step).
    private func revert() {
        // Nothing to ask when nothing changed.
        guard session.dirty else { return }
        let alert = NSAlert() // a native macOS alert
        alert.messageText = "Go back to the chapters in the file?" // the question
        alert.informativeText = "Your changes in this window are undone. You can undo this." // says the revert can itself be undone
        alert.addButton(withTitle: "Cancel") // the safe choice first
        alert.addButton(withTitle: "Revert") // the confirming button
        // Revert only if the second button was pressed.
        if alert.runModal() == .alertSecondButtonReturn { session.revert() }
    }

    /// Shows a failure message in the status line, or does nothing for nil.
    private func report(_ failure: String?) {
        // nil means success: nothing to show.
        guard let failure else { return }
        session.message = failure // the message text
        session.messageIsError = true // in the error colour
    }

    /// Asks for a file, asks whether to replace or add, and imports its chapters.
    private func importChapters() {
        let panel = NSOpenPanel() // a native file-open dialog
        panel.title = "Import chapters from a chapter file or another media file" // dialog title
        panel.message = "Matroska chapter XML, an OGM text file, a CUE sheet, a plain list of times and names, or any media file." // explains which files can be imported
        panel.allowsMultipleSelection = false // one file at a time
        panel.canChooseDirectories = false // files only, not folders
        // Leave if the person cancelled.
        guard panel.runModal() == .OK, let url = panel.url else { return }
        // Chapter-file extensions are read as text kinds; any other file is treated as a media file.
        let ordinary = ["xml", "txt", "cue", "chapters", "ogm", "text"].contains(url.pathExtension.lowercased())
        let alert = NSAlert() // a native alert asking how to import
        alert.messageText = "Import these chapters" // alert title
        // Adding as a new set is possible only in Matroska and WebM, which hold several chapter sets.
        let canAdd = session.output == "mkv" || session.output == "webm"
        // The alert's body depends on whether adding is possible.
        alert.informativeText = canAdd
            // If adding is possible, offer both choices in the text.
            ? "Replace the chapters in this window, or add them as a new chapter set next to the ones you have?"
            // Otherwise say that the imported chapters replace the current ones.
            : "This format keeps one chapter set, so the imported chapters replace the ones in this window."
        alert.addButton(withTitle: "Replace") // first button: replace the chapters in this window
        if canAdd { alert.addButton(withTitle: "Add as New Set") } // second button, offered only when adding is possible
        alert.addButton(withTitle: "Cancel") // cancel is last
        // Run the alert; the response says which button was pressed.
        let answer = alert.runModal()
        // "Add as New Set" is the second button.
        let adding = canAdd && answer == .alertSecondButtonReturn
        // Leave on Cancel.
        guard answer == .alertFirstButtonReturn || adding else { return }
        // Import without blocking the screen.
        Task {
            // Chapter files (xml, txt, cue...) are imported as text kinds; any other file is read as a media file and its chapters taken.
            report(ordinary ? await session.importFile(path: url.path, kind: nil, adding: adding)
                   : await session.importFromOtherFile(url, adding: adding))
        }
    }

    /// Asks for an export format and a place, then writes the chapters there.
    private func exportChapters() {
        let alert = NSAlert() // a native alert asking for the format
        alert.messageText = "Export the chapters" // alert title
        alert.informativeText = "Matroska XML keeps everything. The OGM text file and the plain list keep the first set's top-level chapters, one name each." // says what each format keeps
        alert.addButton(withTitle: "Matroska XML") // first button
        alert.addButton(withTitle: "OGM Text") // second button
        alert.addButton(withTitle: "Plain List") // third button
        alert.addButton(withTitle: "Cancel") // cancel is last
        // Pairs of (the worker's name for the format, the file extension to suggest).
        let kinds: [(String, String)] = [("xml", "xml"), ("ogm", "txt"), ("plain", "txt")]
        // Button number counted from the first button; Cancel gives an index outside `kinds`.
        let index = alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        // Leave on Cancel.
        guard kinds.indices.contains(index) else { return }
        let panel = NSSavePanel() // a native save dialog
        panel.title = "Save the chapters" // dialog title
        // The suggested file name: the source's name plus " chapters." and the extension.
        panel.nameFieldStringValue = session.source.deletingPathExtension().lastPathComponent + " chapters." + kinds[index].1
        // Leave if the person cancelled.
        guard panel.runModal() == .OK, let url = panel.url else { return }
        // Export without blocking the screen; a failure is shown in the status line.
        Task { report(await session.export(kind: kinds[index].0, to: url)) }
    }

    /// Builds the set of actions the Chapters menu uses, from the current state of the session and player.
    private func menuActions() -> ChapterActions {
        let chosen = model.actions(for: session) // what the player and selection currently allow
        var actions = ChapterActions() // start from the default (everything disabled)
        actions.canUse = session.loaded && !session.busy && !session.locked // the file is read and nothing is running
        actions.canAdd = chosen.canAdd && !session.busy && !session.locked // adding needs a place to add and no running work
        actions.canSet = chosen.canSet && player.isReady && !session.locked // setting a time needs the player to be ready
        actions.canGo = chosen.canGo && player.isReady // going to a chapter needs the player to be ready
        actions.canSave = !isOutput && session.dirty && !session.hasErrors && !session.busy && !session.locked // saving applies only to an in-place edit with changes, no errors and nothing running
        actions.canUndo = session.undoManager.canUndo && !session.locked // Undo is on when the undo manager has something and the list is unlocked
        actions.canRedo = session.undoManager.canRedo && !session.locked // Redo likewise
        actions.undo = { session.undoManager.undo() } // Undo through this tab's own manager
        actions.redo = { session.undoManager.redo() } // Redo through this tab's own manager
        actions.addAtPlayer = { chosen.addHere() } // add a chapter at the player's position
        actions.addAtStart = { session.addAtStart() } // add a chapter at the start
        actions.addAtEnd = { session.addAtEnd() } // add a chapter at the end
        actions.setStart = { chosen.setStart() } // set the chosen chapter's start from the player
        actions.setEnd = { chosen.setEnd() } // set the chosen chapter's end from the player
        actions.goToStart = { chosen.goToStart() } // move the player to the chosen chapter's start
        actions.playPause = { player.togglePlay() } // play or pause
        actions.stepBack = { player.step(forward: false, shift: false, option: false) } // one picture back
        actions.stepForward = { player.step(forward: true, shift: false, option: false) } // one picture forward
        actions.bigStepBack = { player.step(forward: false, shift: true, option: false) } // a bigger step back
        actions.bigStepForward = { player.step(forward: true, shift: true, option: false) } // a bigger step forward
        actions.expandAll = { session.expandAll() } // unfold all rows
        actions.collapseAll = { session.collapseAll() } // fold all rows
        actions.importChapters = { importChapters() } // import chapters
        actions.exportChapters = { exportChapters() } // export chapters
        actions.revert = { revert() } // revert to the file's list
        actions.save = { save() } // save
        // Generating an edition needs a loaded list with at least one set and no running work.
        actions.canGenerateEdition = session.loaded && !session.busy && !session.locked && !session.document.editions.isEmpty
        // Open the filter sheet with the current selection.
        actions.generateEdition = { session.editionFilter = EditionFilterOpening(selection: session.selection) }
        // Generate Chapter Pictures follows its own rule (the button's tooltip says why not).
        actions.canGeneratePictures = session.generatePictures.enabled
        // Make the missing pictures.
        actions.generatePictures = { Task { await session.generateChapterPictures() } }
        // Suggest Chapters needs a loaded, idle file.
        actions.canSuggest = session.canSuggest
        // Open the suggest sheet with the current selection.
        actions.suggestChapters = { session.suggest = SuggestOpening(selection: session.selection) }
        // The selected chapter's path, or nil when a set is selected or nothing is.
        let picturePath = session.selection.flatMap { $0.isEdition ? nil : $0 }
        // Whether that chapter's set can be edited.
        let editableHere = picturePath.map { session.isEditable($0) } ?? false
        // Picture actions need an editable chapter and no running work.
        actions.canPicture = editableHere && session.loaded && !session.locked && !session.busy
        // Removing a picture needs a chapter that actually has one.
        actions.canRemovePicture = actions.canPicture && picturePath.flatMap { session.document.chapter(at: $0)?.picture } != nil
        // Open the picture chooser for the selected chapter.
        actions.choosePicture = { if let picturePath { session.chooseImage(for: picturePath) } }
        // Use the player's current picture.
        actions.usePicture = { chosen.usePicture() }
        // Remove the chapter's picture.
        actions.removePicture = { if let picturePath { session.removePicture(at: picturePath) } }
        // Tell the menu whether the list is hidden, so it can say Show or Hide.
        actions.listHidden = listHidden
        actions.toggleList = { toggleList() } // toggle the list column
        actions.resetLayout = { resetLayout() } // put the panes back to their default sizes
        return actions // all actions, ready to publish to the menu
    }

    // MARK: Layout

    /// The top of the window: title, file facts, the file picker for several tabs and an explanation.
    private var header: some View {
        VStack(alignment: .leading, spacing: 6) { // the header stack
            HStack { // title row
                // The title says whether chapters are for a new file or for this file.
                Text(isOutput ? "Chapters for the new \(outputName) file" : "Chapters of \(session.name)").font(.headline)
                Spacer() // pushes the facts right
                // Show facts only once the file is read.
                if let info = session.info {
                    // Format and chapter count, then the file's length when known.
                    Text("\(info.format.uppercased()) · \(session.document.chapterCount) chapters"
                         + (info.duration.map { " · " + session.lengthText($0) } ?? ""))
                        .font(.caption).foregroundStyle(.secondary) // small grey text
                }
            }
            // The file picker appears only when more than one file is open.
            if model.sessions.count > 1 {
                HStack { // picker and close button side by side
                    // The picker is bound to the active tab; the setter activates the tab with the chosen id.
                    Picker("File", selection: Binding(get: { model.activeID ?? session.id },
                                                      set: { id in if let next = model.sessions.first(where: { $0.id == id }) { model.activate(next) } })) {
                        // Each tab is named by its file, with a bullet when it has unsaved changes.
                        ForEach(model.sessions) { Text($0.name + ($0.dirty ? " •" : "")).tag($0.id) }
                    }
                    .pickerStyle(.segmented).labelsHidden() // a segmented control with no label
                    // Close a tab (the first file cannot be closed this way).
                    Button("Close This File") { model.close(session) }
                        .disabled(session.id == model.sessions.first?.id || session.busy || session.locked) // greyed for the first file, and while busy or locked
                }
            }
            // Different explanations for chapters chosen for a remux and chapters saved into the file.
            if isOutput {
                Text("These chapters are written into the new file the remux makes. The file you are remuxing is not changed.") // explains that the file being remuxed is untouched
                    .font(.caption).foregroundStyle(.secondary) // small grey text
            } else {
                Text("Saving puts the new chapters in a checked copy that replaces this file. The pictures and sound are not changed, and the old file goes to the Trash.") // explains that saving replaces the file via a checked copy and sends the old one to the Trash
                    .font(.caption).foregroundStyle(.secondary) // small grey text
            }
        }
    }

    /// The row of buttons above the chapters. When the window is too narrow for the full row, the compact one is used:
    /// the same buttons with only their icons or shorter names, so that none disappears (D-136).
    private var toolbar: some View {
        // ViewThatFits picks the first layout that fits the width.
        ViewThatFits(in: .horizontal) {
            toolbarRow(compact: false).labelStyle(.titleAndIcon) // full buttons with titles and icons
            toolbarRow(compact: true).labelStyle(.iconOnly) // the same buttons shortened to icons if the full ones do not fit
        }
    }

    /// One row of toolbar buttons, in the full or compact form.
    private func toolbarRow(compact: Bool) -> some View {
        HStack(spacing: 8) { // buttons with 8 points between
            Button { undoManager.undo() } label: { Label("Undo", systemImage: "arrow.uturn.backward") } // Undo through this tab's manager
                .disabled(!undoManager.canUndo || session.locked).help("Undo (Command-Z) in this file") // greyed when nothing to undo or the list is locked
            Button { undoManager.redo() } label: { Label("Redo", systemImage: "arrow.uturn.forward") } // Redo through this tab's manager
                .disabled(!undoManager.canRedo || session.locked).help("Redo (Shift-Command-Z) in this file") // greyed when nothing to redo or the list is locked
            Divider().frame(height: 16) // a short vertical line between button groups
            // The label is shortened when compact.
            Button(compact ? "Add Chapter" : "Add Chapter at Player Position") { menuActions().addAtPlayer() }
                .disabled(!session.loaded || session.locked || session.busy).help("Add Chapter at Player Position: Option-Command-N, or N in the player") // greyed until the file is read, and while a job runs
            Button("Suggest Chapters…") { session.suggest = SuggestOpening(selection: session.selection) } // opens the Suggest Chapters sheet
                .disabled(!session.canSuggest).help("Look through the file for good places to start chapters") // greyed until the file is read, and while a job runs
            Button(compact ? "Pictures" : "Generate Chapter Pictures") { Task { await session.generateChapterPictures() } } // makes a picture for each chapter that has none (first clear picture without text near its start)
                .disabled(!session.generatePictures.enabled)
                .help(session.generatePictures.reason ?? "Make a picture for each chapter that has none, from the first clear picture without text near its start") // the reason it is greyed, when it is
            // While the pictures are being made, Stop ends the work and nothing is added.
            if session.picturesWorking { Button("Stop") { session.stopReading() }.help("Stop making pictures; none are added") }
            Menu("Edit") { ChapterMenuContent(session: session, model: model, path: session.selection) } // the Edit menu with the same items as the right-click menu
                .menuStyle(.borderlessButton).fixedSize().disabled(!session.loaded || session.locked || session.busy) // borderless, natural size, greyed like the add button
                .accessibilityLabel("Edit the chapter list: add, duplicate, remove and more") // VoiceOver label
            Spacer(minLength: 0) // pushes the remaining buttons right
            Button { toggleList() } label: { // show or hide the chapter list column
                // The label says what pressing it will do.
                Label(listHidden ? "Show Chapter List" : "Hide Chapter List", systemImage: "sidebar.left")
            }
            .controlSize(.small).help("Show or hide the chapter list and details (Control-Command-S)") // small, with a tooltip naming the shortcut
            .accessibilityLabel(listHidden ? "Show Chapter List" : "Hide Chapter List") // VoiceOver label
            Button("Expand All") { session.expandAll() }.controlSize(.small) // unfold all rows
            Button("Collapse All") { session.collapseAll() }.controlSize(.small) // fold all rows
        }
    }

    /// The chapter list and details on the left, the player and checks on the right, with dividers that can be dragged;
    /// the player takes the room the others do not keep (D-139).
    private var content: some View {
        VStack(spacing: 10) { // the content stack: toolbar, then the four panes
            toolbar // the toolbar row
            // The four panes, each built by its closure below.
            ChapterEditorPanes(listHidden: listHidden, checksHidden: checksHidden, generation: layoutGeneration) {
                ChapterTreeView(session: session, model: model) // the chapter tree
                    .frame(maxWidth: .infinity, maxHeight: .infinity) // fill all the room it is given
                    .disabled(session.locked || session.busy) // greyed while a save or check runs
            } details: { // `details:` is the trailing-closure label for the details pane.
                ChapterDetailView(session: session, model: model, video: player.video) // the details pane
                    .frame(maxWidth: .infinity, maxHeight: .infinity) // fill the room
                    .disabled(session.locked || session.busy) // greyed while a save or check runs
            } player: { // `player:` is the label for the player pane.
                // The player, with the chapter marks for this tab and the editor's actions.
                ChapterPlayerView(player: player, video: player.video, sound: player.sound, marks: model.marks(for: session),
                                  actions: model.actions(for: session))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading) // fill the room, top-left aligned
            } checks: { // `checks:` is the label for the checks pane.
                // The checks pane, with the toggle that folds it.
                ChapterChecksView(session: session, model: model, hidden: checksHidden, toggle: toggleChecks)
                    .frame(maxWidth: .infinity, alignment: .topLeading) // fill the width, top-left aligned
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity) // the panes fill the window
        }
    }

    /// The bottom row: file buttons, status message, Close and the Save or Use buttons.
    private var footer: some View {
        HStack { // the footer row
            Button("Open Another File…") { model.openAnother() } // open a second file in a new tab, to copy chapters between them
                .disabled(model.anyBusy) // greyed while any tab is busy
                .help("Open a second file, to copy chapters between them") // tooltip
            Button("Import…") { importChapters() }.disabled(!session.loaded || session.locked || session.busy) // import chapters
            Button("Export…") { exportChapters() }.disabled(!session.loaded || session.locked || session.busy) // export chapters
            Button("Revert to File") { revert() }.disabled(!session.dirty || session.locked || session.busy) // revert to the file's own list
            // Show the progress spinner while a job runs.
            if session.busy {
                    ProgressView().controlSize(.small) // the spinner
                    ElapsedNote(what: "Working") // a note of how long the job has run
                }
            // The status message, red for an error, and limited to two lines.
            Text(session.message).font(.caption).foregroundStyle(session.messageIsError ? Color.red : Color.secondary).lineLimit(2)
                .accessibilityLabel(session.message) // VoiceOver reads the message
            Spacer() // pushes the buttons right
            Button("Close", action: close).keyboardShortcut(.cancelAction).disabled(model.anyLocked) // Close is bound to Escape, and greyed while a save or check runs
            // The buttons differ between a remux choice and an in-place edit.
            if isOutput {
                Button("Use the File's Own Chapters") { use(own: true) }.disabled(session.locked || session.busy) // use the file's own chapters, no changes
                Button("Use These Chapters") { use(own: false) } // use the chosen chapters
                    .keyboardShortcut(.defaultAction) // Return key
                    .disabled(!session.loaded || session.hasErrors || session.busy || session.locked) // greyed until the list is loaded and without errors
            } else {
                Button("Save…") { save() } // save the chapters into a checked copy that replaces the file
                    .keyboardShortcut(.defaultAction) // Return key
                    .disabled(!session.loaded || !session.dirty || session.hasErrors || session.busy || session.locked) // greyed until there are changes and no errors
                    .help(session.hasErrors ? "Fix the errors in the checks first" : "Save the chapters in a checked copy that replaces this file") // tooltip: says why Save is greyed when there are errors
            }
        }
    }

    /// The window's content: header, then the list, a spinner or an error, then a divider and the footer.
    var body: some View {
        VStack(alignment: .leading, spacing: 10) { // the window's column
            header // the header
            // Show the editor once the file is read.
            if session.loaded {
                content // the four panes
            } else if session.busy { // While reading: a spinner and how long it has taken.
                VStack { Spacer(); ProgressView("Reading the chapters…"); ElapsedNote(what: "Reading"); Spacer() }.frame(maxWidth: .infinity, minHeight: 300) // centred spinner
            } else {
                // If the read failed, show why and that nothing changed.
                VStack(spacing: 8) {
                    Spacer() // top spacer centres the message
                    // The helper's message, or a fixed sentence.
                    Label(session.message.isEmpty ? "The chapters could not be read." : session.message, systemImage: "exclamationmark.triangle")
                    Text("Nothing was changed.").foregroundStyle(.secondary) // reassures that nothing was changed
                    Spacer() // bottom spacer
                }
                .frame(maxWidth: .infinity, minHeight: 300) // fill the width with at least 300 points of height
            }
            Divider() // a line above the footer
            footer // the footer
        }
        .padding(16) // space around the window
        // Resizable (D-136, D-139): at least today's 1000 × 760, opening at about 80% of the screen (up to 2800 × 1700) or at the remembered size.
        .resizableSheet(minWidth: ChapterEditorOpening.minimum.width, minHeight: ChapterEditorOpening.minimum.height,
                        idealWidth: ChapterEditorOpening.ideal.width, idealHeight: ChapterEditorOpening.ideal.height,
                        autosaveName: "chapterEditor", screenShare: ChapterEditorOpening.screenShare,
                        largestDefault: ChapterEditorOpening.largest)
        // Re-show the checks when errors appear, in this window only.
        .onChange(of: session.hasErrors) { [had = session.hasErrors] now in
            // Shown again for this window, without changing what is remembered.
            if PaneLayout.revealsChecks(hadErrors: had, hasErrors: now) { checksChoice = false }
        }
        // Publish the menu's actions so the Chapters menu can reach this window.
        .focusedSceneValue(\.chapterActions, menuActions())
        // Watch the selected row.
        .onChange(of: session.selection) { new in
            // Clicking a chapter moves the player to its start (plan section 6.3).
            guard let new, !new.isEdition, let chapter = session.document.chapter(at: new), player.isReady,
                  // The second part of the guard: the player must hold this file and the chapter's start must be known.
                  player.source == session.source, let time = session.knownNs(chapter.start) else { return }
            player.seek(toNanoseconds: time) // jump the player to the chapter's start
        }
        // The bulk-change sheet, shown while `session.bulk` is set.
        .sheet(item: $session.bulk) { request in
            ChapterBulkSheet(session: session, request: request) { session.bulk = nil } // the sheet's content; its closure closes the sheet by clearing the request
        }
        // The filter sheet, shown while `session.editionFilter` is set.
        .sheet(item: $session.editionFilter) { opening in
            EditionFilterSheet(session: session, opening: opening) { session.editionFilter = nil } // the sheet's content; its closure closes it
        }
        // The Suggest Chapters sheet, shown while `session.suggest` is set.
        .sheet(item: $session.suggest) { opening in
            SuggestChaptersSheet(session: session, opening: opening) { session.suggest = nil } // the sheet's content; its closure closes it
        }
        // The black-bars sheet, shown while `session.barsPreview` is set.
        .sheet(item: $session.barsPreview) { preview in
            BlackBarsSheet(session: session, preview: preview) // the sheet's content
        }
    }
}
