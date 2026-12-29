// Runs one command of the worker for the Look Up & Tag window and the cover picture, and reads only its own answer lines.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the worker (src/engine/remux_helper.py) answers --catalog-search, --catalog-detail, --catalog-picture,
// --catalog-save and --cover-read with one line `NAME=<run token>:<json>`. This file starts the worker in its own process with
// the run's secret token (sent in the first settings line, as every other run does), can be stopped with SeparateStop, and hands
// back the lines. A line without this run's token is ordinary text and can never be taken for an answer (D-216), so a file's own
// names or tags cannot forge one.

// Foundation: Process, Pipe, JSON (https://developer.apple.com/documentation/foundation).
import Foundation

/// What one worker run printed and how it ended.
struct EngineReply {
    /// The worker's exit status (0 is success).
    let status: Int32
    /// Every line it printed, in order, without line breaks.
    let lines: [String]
    /// True when Stop was pressed (before or during the run).
    let stopped: Bool
}

/// Starting the worker, and reading its answers.
enum EngineCall {
    /// The most ordinary lines kept from one run, so a flood of text cannot grow without end (answer lines are always kept).
    static let keptLines = 4_000

    /// A fresh secret for one run. Only worker lines that carry it are believed.
    static func newToken() -> String { UUID().uuidString }

    /// The JSON of the last answer line called `name` that carries this run's token (see EngineLines).
    static func answer(_ name: String, token: String, in lines: [String]) -> Data? { EngineLines.answer(name, token: token, in: lines) }

    /// The plain reason a failed run gives (see EngineLines).
    static func failureReason(in lines: [String]) -> String? { EngineLines.failureReason(in: lines) }

    /// The environment a worker run starts from: the app's, plus the Settings switches and the picture limits.
    static func environment() -> [String: String] {
        // The same base every worker launch uses.
        var environment = FFmpegChoiceSetting.workerBase()
        // The Settings switches in force now.
        environment.merge(Workflow.settingsEnvironment()) { _, new in new }
        // The picture size limits (D-129).
        environment.merge(PictureSettings.environment) { _, new in new }
        // The app version, for the worker's log.
        let info = Bundle.main.infoDictionary ?? [:]
        environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown")
        return environment
    }

    /// The first line of settings the worker reads: the run token, a name for its log, and (when asked) the catalog keys.
    /// - Parameters:
    ///   - token: this run's token.
    ///   - name: a short name for the worker's log.
    ///   - withCatalogs: true to add the TheTVDB and TMDB keys from the Keychain, the IMDb folder and the Settings ticks.
    ///   - payload: the request text of a command that reads one (Fix Streaming Layout's list of files), sent as `metadataEdits`; nil for the rest.
    static func settingsLine(token: String, name: String, withCatalogs: Bool, payload: String? = nil) -> Data {
        // Credentials start empty.
        // The sound settings are left out: none of these commands touches sound, and the worker keeps its safe defaults.
        var settings: [String: String] = ["key": "", "pin": "", "runToken": token, "jobName": name]
        if let payload { settings["metadataEdits"] = payload }
        if withCatalogs {
            // A key that cannot be read leaves that catalog "not set up"; the window says so against its row.
            if let credentials = try? TVDBCredentials.load() { settings["key"] = credentials.key; settings["pin"] = credentials.pin }
            if let tmdb = try? TVDBCredentials.load(account: "TMDB") { settings["tmdb"] = tmdb.key }
            settings["imdbDirectory"] = UserDefaults.standard.string(forKey: "imdbDatasetDirectory") ?? ""
            // The Settings ticks, as a JSON text, so the worker's own defaults agree with Settings.
            let payload = CatalogChoices.workerPayload(in: UserDefaults.standard, skipAll: false)
            if let data = try? JSONSerialization.data(withJSONObject: payload) { settings["catalogs"] = String(decoding: data, as: UTF8.self) }
        }
        return (try? JSONEncoder().encode(settings)) ?? Data("{}".utf8)
    }

    /// Runs one worker command off the main thread and waits for it.
    /// - Parameters:
    ///   - script: the worker script inside the app.
    ///   - arguments: the command and its one argument, for example ["--cover-read", "/path/file.mkv"].
    ///   - name: a short name for the worker's log.
    ///   - token: this run's token (see `newToken`); the worker repeats it on its answer lines.
    ///   - withCatalogs: true when the command may look something up online (needs the catalog keys).
    ///   - stop: the Stop button's hold on this run, or nil when it cannot be stopped.
    ///   - payload: the command's request text, sent in the settings (see `settingsLine`).
    /// - Returns: the exit status and lines. A run that could not start has status -1 and one plain line saying so.
    static func run(script: URL, arguments: [String], name: String, token: String, withCatalogs: Bool,
                    stop: SeparateStop?, payload: String? = nil) async -> EngineReply {
        // A Stop pressed before the start means nothing is started.
        if stop?.requested == true { return EngineReply(status: -1, lines: [], stopped: true) }
        return await Task.detached(priority: .userInitiated) { () -> EngineReply in
            let worker = Process()
            let output = Pipe()
            let settingsPipe = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B no .pyc files, -u unbuffered, -X faulthandler for a crash trace; then the script, the settings switch and the command.
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, "--settings-input"] + arguments
            worker.environment = environment()
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            worker.standardInput = settingsPipe
            worker.standardOutput = output
            worker.standardError = output
            do {
                // The keys are read here, off the main thread, because the Keychain may take a moment.
                let settings = settingsLine(token: token, name: name, withCatalogs: withCatalogs, payload: payload)
                try worker.run()
                // A Stop pressed from now on ends this worker (and one pressed already ends it at once).
                stop?.attach(worker)
                try? output.fileHandleForWriting.close()
                try? settingsPipe.fileHandleForReading.close()
                let input = settingsPipe.fileHandleForWriting
                // A worker that has died must give an error on write, not end the app with a broken-pipe signal.
                _ = fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1)
                try input.write(contentsOf: settings + Data("\n".utf8))
                try? input.close()
            } catch {
                return EngineReply(status: -1, lines: ["The helper could not be started."], stopped: stop?.requested == true)
            }
            var kept: [String] = []
            do {
                for try await line in output.fileHandleForReading.bytes.lines {
                    // Answer lines are always kept; ordinary text stops at a limit.
                    if line.hasPrefix("MEEDYA_") || kept.count < keptLines { kept.append(line) }
                }
            } catch {}
            worker.waitUntilExit()
            stop?.detach()
            try? output.fileHandleForReading.close()
            return EngineReply(status: worker.terminationStatus, lines: kept, stopped: stop?.requested == true)
        }.value
    }
}
