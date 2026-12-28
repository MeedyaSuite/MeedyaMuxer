// The three disc questions the Save from a Disc sheet asks the helper: list a disc, check a path of scenes, make scene pictures (D-469, D-476).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: each call runs one command of src/engine/remux_helper.py through ChapterWorker.lines (the same process set-up,
// environment and stop handling as the chapter commands) and reads the one answer line with DiscRules.outcome. The helper mounts a
// disc image itself and lets it go before it exits, even when stopped; the app never mounts or holds a disc. Saving is not done
// here: the queue runs `--save-disc` through its ordinary job runner.

import Foundation // JSON, URL

/// The disc commands, as calls the sheet can wait for.
enum DiscEngine {
    /// The most pictures one call may ask for (the helper's own limit).
    static let mostPictures = 200
    /// How wide the preview pictures are, in pixels (the helper accepts 64 to 640).
    static let pictureWidth = 160

    // The shape of the `--check-disc-path` request.
    private struct CheckRequest: Encodable {
        var source: DiscSourceSpec
        var version: String
        var scenes: [DiscScenePick]
        var chapters: String
    }
    // The shape of the `--disc-scene-pictures` request.
    private struct PictureRequest: Encodable {
        var source: DiscSourceSpec
        var scenes: [DiscScenePick]
        var folder: String
        var width: Int
    }

    // Encode a request as the single JSON text the helper takes as its argument.
    private static func text<T: Encodable>(_ value: T) throws -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return String(decoding: try encoder.encode(value), as: UTF8.self)
    }

    // Run one command and return the JSON of its answer line, or throw the helper's plain sentence.
    private static func answer(script: URL, mode: String, argument: String, prefix: String, owner: AnyObject?,
                               onLine: (@Sendable (String) -> Void)? = nil) async throws -> Data {
        let run: (status: Int32, lines: [String])
        do { run = try await ChapterWorker.lines(script: script, mode: mode, argument: argument, owner: owner, onLine: onLine) }
        catch let failure as ChapterWorker.Failure { throw DiscFailure(message: failure.message) }
        switch DiscRules.outcome(prefix: prefix, status: run.status, lines: run.lines) {
        case .success(let data): return data
        case .failure(let failure): throw failure
        }
    }

    /// List a disc: its versions, angles and scenes (`--list-disc`). A copy-protected disc is an ordinary answer (see DiscRules.refusal).
    /// - Parameters:
    ///   - script: the helper script inside the app.
    ///   - spec: what was opened.
    ///   - owner: who asked, so that a stop can find this run.
    /// - Throws: `DiscFailure` with a plain sentence.
    static func list(script: URL, spec: DiscSourceSpec, owner: AnyObject?) async throws -> DiscListing {
        let data = try await answer(script: script, mode: "--list-disc", argument: try text(spec), prefix: "MEEDYA_DISC=", owner: owner)
        do { return try JSONDecoder().decode(DiscListing.self, from: data) } catch { throw DiscFailure(message: DiscTexts.unreadableListing) }
    }

    /// Check a chosen path of scenes against the disc as it is now (`--check-disc-path`). Writes nothing.
    /// - Parameters:
    ///   - script: the helper script.
    ///   - spec: what was opened.
    ///   - version: the version the path started from.
    ///   - picks: the ticked scenes, in order.
    ///   - everyScene: true for "a chapter at every scene".
    ///   - owner: who asked.
    /// - Throws: `DiscFailure` with a plain sentence.
    static func checkPath(script: URL, spec: DiscSourceSpec, version: String, picks: [DiscScenePick], everyScene: Bool, owner: AnyObject?) async throws -> DiscPathCheck {
        let request = CheckRequest(source: spec, version: version, scenes: picks, chapters: everyScene ? "every-scene" : "disc")
        let data = try await answer(script: script, mode: "--check-disc-path", argument: try text(request), prefix: "MEEDYA_DISC_PATH=", owner: owner)
        do { return try JSONDecoder().decode(DiscPathCheck.self, from: data) } catch { throw DiscFailure(message: DiscTexts.unreadableListing) }
    }

    /// Make a small preview picture for each pick (`--disc-scene-pictures`), handing each one over as it is made.
    /// - Parameters:
    ///   - script: the helper script.
    ///   - spec: what was opened.
    ///   - picks: at most 200 scenes with their angles.
    ///   - folder: an existing folder outside the disc, for the pictures.
    ///   - owner: who asked.
    ///   - onPicture: called from a background thread for each picture line (a file path, or a plain error for that scene).
    /// - Throws: `DiscFailure` for a refused request or a failure of the whole command.
    static func pictures(script: URL, spec: DiscSourceSpec, picks: [DiscScenePick], folder: URL, owner: AnyObject?,
                         onPicture: @escaping @Sendable (DiscPictureLine) -> Void) async throws {
        guard picks.count <= mostPictures else { throw DiscFailure(message: "Ask for at most \(mostPictures) scene pictures at a time.") }
        let argument = try text(PictureRequest(source: spec, scenes: picks, folder: folder.path, width: pictureWidth))
        let prefix = "MEEDYA_DISC_PICTURE="
        let handoff: @Sendable (String) -> Void = { line in
            guard line.hasPrefix(prefix), let picture = try? JSONDecoder().decode(DiscPictureLine.self, from: Data(line.dropFirst(prefix.count).utf8)) else { return }
            onPicture(picture)
        }
        let run: (status: Int32, lines: [String])
        do { run = try await ChapterWorker.lines(script: script, mode: "--disc-scene-pictures", argument: argument, owner: owner, onLine: handoff) }
        catch let failure as ChapterWorker.Failure { throw DiscFailure(message: failure.message) }
        // A clean exit is the end of the pictures; anything else is the helper's own sentence (for example, the disc is held by another copy of the app).
        if run.status != 0 {
            if case .failure(let failure) = DiscRules.outcome(prefix: "\u{0}", status: run.status, lines: run.lines) { throw failure }
        }
    }
}
